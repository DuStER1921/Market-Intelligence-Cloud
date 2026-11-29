"""P1: bounded private partition storage. Single writer; no delete or sharing."""
import gzip
import io
import json
import re
from scripts.drive_storage import API, UPLOAD, FIELDS, MIME_FOLDER, Drive, StorageError, require, valid_id, digest

PROJECT_CAP = 1_000_000_000
FREE_RESERVE = 2_000_000_000
MAX_FILE = 2_000_000
MAX_RAW = 8_000_000
SCHEMA = "mic-partition-v1"
GZIP = "application/gzip"
JSON = "application/json"

def safe_name(name):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) and name not in (".",".."), "INVALID_OBJECT_NAME")
    return name

def natural(value):
    require(type(value) in (str,int) and re.fullmatch(r"[0-9]{1,20}",str(value)), "INVALID_BYTE_COUNT")
    return int(value)

def pack(raw):
    require(isinstance(raw,bytes) and len(raw)<=MAX_RAW,"RAW_SIZE_CAP")
    data=gzip.compress(raw,compresslevel=6,mtime=0)
    require(len(data)<=MAX_FILE,"COMPRESSED_SIZE_CAP")
    return data

def unpack(data):
    require(isinstance(data,bytes) and len(data)<=MAX_FILE,"COMPRESSED_SIZE_CAP")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            raw=stream.read(MAX_RAW+1)
    except (OSError,EOFError) as exc:
        raise StorageError("INVALID_GZIP") from None
    require(len(raw)<=MAX_RAW,"RAW_SIZE_CAP")
    return raw

def json_bytes(obj):
    return (json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

class PartitionStore:
    def __init__(self,drive,root,parent):
        self.drive=drive
        self.root=valid_id(root)
        self.parent=valid_id(parent)
        self.drive.verify_root(self.root,self.parent)

    def children(self,parent):
        return self.drive.list("'"+valid_id(parent)+"' in parents and trashed = false")

    def lookup(self,parent,name):
        found=self.drive.list("'"+valid_id(parent)+"' in parents and trashed = false and name = '"+safe_name(name)+"'")
        require(len(found)<=1,"DUPLICATE_OBJECT")
        return found[0] if found else None

    def verify_meta(self,meta,parent,name,mime,props=None):
        require(meta.get("parents")==[parent] and meta.get("name")==name and meta.get("mimeType")==mime
                and meta.get("ownedByMe") is True and meta.get("shared") is False
                and meta.get("trashed") is False,"OBJECT_METADATA_MISMATCH")
        if props is not None:
            require(meta.get("appProperties")==props,"OBJECT_PROPERTIES_MISMATCH")
        return meta

    def folder(self,parent,name):
        require(parent==self.root,"OUTSIDE_STORAGE_ROOT")
        self.drive.verify_root(self.root,self.parent)
        props={"mic_schema":SCHEMA,"kind":"dataset"}
        found=self.lookup(parent,name)
        if found is None:
            self.check_budget(0)
            found=self.drive.create({"name":name,"mimeType":MIME_FOLDER,"parents":[parent],"appProperties":props})
        meta=self.verify_meta(self.drive.private(found["id"]),parent,name,MIME_FOLDER,props)
        again=self.lookup(parent,name)
        require(again is not None and again["id"]==meta["id"],"FOLDER_IDENTITY_MISMATCH")
        return meta["id"]

    def project_bytes(self):
        # Count only app-visible data under the dedicated root. No unrelated Drive listing.
        pending=[self.root]; seen=set(); total=0
        while pending:
            parent=pending.pop()
            require(parent not in seen and len(seen)<64,"PROJECT_FOLDER_CAP")
            seen.add(parent)
            for meta in self.children(parent):
                require(meta.get("parents")==[parent] and meta.get("ownedByMe") is True and meta.get("shared") is False
                        and meta.get("trashed") is False,"PROJECT_PRIVACY_MISMATCH")
                if meta.get("mimeType")==MIME_FOLDER:
                    pending.append(valid_id(meta["id"]))
                else:
                    total+=natural(meta.get("size"))
        return total

    def check_budget(self,incoming):
        require(type(incoming) is int and 0<=incoming<=MAX_FILE,"INVALID_INCOMING_SIZE")
        quota=self.drive.json("GET",API+"/about",params={"fields":"storageQuota(limit,usage)"})["storageQuota"]
        limit,used=natural(quota.get("limit")),natural(quota.get("usage"))
        require(limit-used-incoming>=FREE_RESERVE,"ACCOUNT_FREE_RESERVE")
        require(self.project_bytes()+incoming<=PROJECT_CAP,"PROJECT_BYTE_CAP")

    def read(self,parent,name,mime,meta=None):
        meta=meta or self.lookup(parent,name)
        require(meta is not None,"MISSING_OBJECT")
        verified=self.verify_meta(self.drive.private(meta["id"]),parent,name,mime)
        props=verified.get("appProperties",{})
        require(props.get("mic_schema")==SCHEMA and re.fullmatch(r"[a-f0-9]{64}",props.get("sha256","")),"INVALID_OBJECT_DIGEST")
        size=natural(verified.get("size"))
        require(size<=MAX_FILE,"OBJECT_SIZE_CAP")
        # A bounded streaming download prevents an untrusted response exhausting memory.
        with self.drive.request("GET",API+"/files/"+valid_id(verified["id"]),params={"alt":"media"},stream=True) as response:
            require(response.status_code==200,"OBJECT_READ_HTTP")
            chunks=[]; received=0
            for chunk in response.iter_content(chunk_size=65536):
                received+=len(chunk)
                require(received<=MAX_FILE,"OBJECT_DOWNLOAD_CAP")
                chunks.append(chunk)
        data=b"".join(chunks)
        require(len(data)==size and digest(data)==props["sha256"],"OBJECT_INTEGRITY_FAIL")
        return verified,data

    def write(self,parent,name,mime,data,extra,previous=None):
        require(mime in (JSON,GZIP) and isinstance(data,bytes) and len(data)<=MAX_FILE,"INVALID_OBJECT_PAYLOAD")
        require(not ({"mic_schema","sha256"} & set(extra)),"RESERVED_PROPERTY")
        props={"mic_schema":SCHEMA,"sha256":digest(data),**extra}
        self.drive.verify_root(self.root,self.parent)
        owner=self.drive.private(parent)
        require(parent==self.root or (owner.get("parents")==[self.root] and owner.get("mimeType")==MIME_FOLDER
                and owner.get("appProperties")=={"mic_schema":SCHEMA,"kind":"dataset"}),"OUTSIDE_STORAGE_ROOT")
        found=self.lookup(parent,name)
        if found:
            old,raw=self.read(parent,name,mime,found)
            if raw==data and old["appProperties"]==props:
                return "unchanged"
            require(previous is not None and old["id"]==previous["id"] and old["appProperties"]==previous["appProperties"],
                    "UNEXPECTED_EXISTING_OBJECT")
            # Only an explicitly open partition may be replaced. Registries and sealed data are immutable.
            require(old["appProperties"].get("state")=="open" and extra.get("state") in ("open","sealed"),"IMMUTABLE_OBJECT")
        else:
            require(previous is None,"PREVIOUS_OBJECT_MISSING")
        self.check_budget(len(data))
        metadata={"name":name,"mimeType":mime,"appProperties":props}
        if found is None:
            result=self.drive.create({**metadata,"parents":[parent]},data)
        else:
            # Atomic metadata+media PATCH on the same ID; no retry on ambiguous outcome.
            boundary="mic-"+digest(data)[:32]
            head=("--"+boundary+"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n").encode()
            part=("\r\n--"+boundary+"\r\nContent-Type: "+mime+"\r\n\r\n").encode()
            payload=head+json_bytes(metadata)+part+data+("\r\n--"+boundary+"--\r\n").encode()
            response=self.drive.request("PATCH",UPLOAD+"/"+valid_id(found["id"]),
                 params={"uploadType":"multipart","fields":FIELDS},
                 headers={"Content-Type":"multipart/related; boundary="+boundary},data=payload)
            require(response.status_code==200,"PARTITION_UPDATE_HTTP_"+str(int(response.status_code)))
            result=response.json()
            require(result.get("id")==found["id"],"UPDATE_ID_MISMATCH")
        after=self.lookup(parent,name)
        require(after is not None and after["id"]==result["id"],"WRITE_IDENTITY_MISMATCH")
        verified,actual=self.read(parent,name,mime,after)
        require(actual==data and verified["appProperties"]==props,"WRITE_READBACK_FAIL")
        self.drive.verify_root(self.root,self.parent)
        return "updated" if found else "created"
