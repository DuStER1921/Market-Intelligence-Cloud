import unittest
from decimal import Decimal
import numpy as np
import pandas as pd
from scripts import stock_rotation as r,stock_collector as s,rotation_metrics as m
from scripts.drive_storage import StorageError

NOW=pd.Timestamp("2026-11-27T16:02:00Z")
CAL=s.calendar(NOW)

def intra(now=NOW):
    session=s.available_sessions(CAL,"intraday",now)[-1]
    grid,_=s.grid(CAL,session,"intraday",now)
    return [(*row[:-1],s.iso(now)) for row in s.fake_fetch("intraday",s.INTRADAY,session,grid,None,CAL)]

def daily_fixture(now):
    last=s.available_sessions(CAL,"daily",now)[-1]
    sessions=list(CAL.sessions_in_range(CAL.session_offset(last,-121),last))
    rng=np.random.default_rng(17)
    market=100*np.cumprod(1+rng.normal(.001,.01,len(sessions)))
    output={}
    for i,day in enumerate(sessions):
        grid,_=s.grid(CAL,day,"daily",now)
        rows=s.fake_fetch("daily",s.DAILY,day,grid,None,CAL)
        output[s.session_name(day)]=[(*row[:10],s.decimal_string(str(market[i]*(1+j*.01)+
                                (i%3)*j*.001)),s.iso(now)) for j,row in enumerate(rows)]
    return output

class StockRotationTests(unittest.TestCase):
    def test_intraday_common_grid_and_share(self):
        q=r.intraday(intra(),NOW,CAL)
        self.assertEqual((len(q["rows"]),q["bars_per_symbol"]),(11,15))
        self.assertTrue(all(row["relative_to_spy_pp"]==0 for row in q["rows"]))
        self.assertAlmostEqual(float(sum(row["sector_turnover_share_pct"] for row in q["rows"])),100)
    def test_early_close_not_full_day_assumption(self):
        now=pd.Timestamp("2026-11-27T19:00:00Z")
        q=r.intraday(intra(now),now,CAL)
        self.assertTrue(q["session_complete"])
        self.assertEqual(q["bars_per_symbol"],42)
    def test_weekend_previous_session(self):
        now=pd.Timestamp("2026-11-28T12:00:00Z")
        self.assertEqual(r.intraday(intra(now),now,CAL)["session"],"2026-11-27")
    def test_missing_row(self):
        with self.assertRaises(StorageError):
            r.intraday(intra()[:-1],NOW,CAL)
    def test_future_row(self):
        rows=intra()
        rows[-1]=(*rows[-1][:-1],s.iso(NOW+pd.Timedelta(seconds=1)))
        with self.assertRaisesRegex(StorageError,"FUTURE_OBSERVATION"):
            r.intraday(rows,NOW,CAL)
    def test_daily_exact_xnys_window(self):
        now=pd.Timestamp("2026-11-28T12:00:00Z")
        rows=daily_fixture(now)
        self.assertEqual(len(rows),122)
        q=r.daily(rows,now,CAL)
        self.assertEqual((len(q["rows"]),q["asof_session"]),(11,"2026-11-27"))
        self.assertFalse(q["historical_pit"])
        self.assertEqual(q["training_last_session"],"2026-11-25")
    def test_daily_missing_session(self):
        now=pd.Timestamp("2026-11-28T12:00:00Z")
        rows=daily_fixture(now);rows.pop(next(iter(rows)))
        with self.assertRaisesRegex(StorageError,"DAILY_COVERAGE"):
            r.daily(rows,now,CAL)
    def test_mixed_adjusted_snapshots_rejected(self):
        now=pd.Timestamp("2026-11-28T12:00:00Z")
        rows=daily_fixture(now)
        first=rows[next(iter(rows))]
        first[0]=(*first[0][:-1],s.iso(now-pd.Timedelta(seconds=1)))
        with self.assertRaisesRegex(StorageError,"MIXED_ADJUSTMENT"):
            r.daily(rows,now,CAL)
