"""Moved into the estrec package: use `estrec.from_pyfixest(fit, data)`.

This file remains so that scripts written against the old converter keep working:
`from estimation_pyfixest import to_record` now imports estrec's.
"""

from estrec.pyfixest import CONVERTER, canonical, from_pyfixest, to_record  # noqa: F401
