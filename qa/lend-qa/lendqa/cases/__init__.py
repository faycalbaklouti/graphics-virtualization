from . import s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12

VERIFIERS = {"S01": s01.verify, "S02": s02.verify, "S03": s03.verify, "S04": s04.verify,
             "S05": s05.verify, "S06": s06.verify, "S07": s07.verify, "S08": s08.verify,
             "S09": s09.verify, "S10": s10.verify, "S11": s11.verify, "S12": s12.verify}
