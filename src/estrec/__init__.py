# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ted Matherly and the estrec contributors
"""Reference tools for estrec: write, read, validate and redact records
and collections of records.

    import estrec as ef
    rec = ef.new_record(parameters, estimator={"family": "linear", "method": "ols"})
    ef.write(rec, "model.estrec.json")
    issues = ef.validate(ef.read("model.estrec.json"))

The specification is spec/estrec.md in https://github.com/estrec/estrec.
"""

__version__ = "0.2.0.dev0"

from . import show, table
from .collection import (
    COLLECTION_SCHEMA,
    add_event,
    is_collection,
    iter_members,
    loads_collection,
    member_sha256,
    new_collection,
    new_member,
    read_collection,
    redact_collection,
    reduce_collection,
    validate_collection,
    write_collection,
)
from .records import (
    CORE,
    DEFAULT_IDENTIFYING,
    DEFAULT_LEVEL,
    FAIL_BYTES,
    LEVELS,
    PACKAGED_SCHEMAS,
    SCHEMA,
    WARN_BYTES,
    WARN_ELEMENTS,
    EstimationError,
    Issue,
    Schemas,
    add_digest,
    add_test,
    attachment,
    attachment_path,
    canonical_json,
    check_digest,
    core_digest,
    count_elements,
    decode_nonfinite,
    fields_above,
    identifying_paths,
    jsonschema_check,
    level_marks,
    levels_table,
    load_schemas,
    load_structure,
    loads,
    main,
    new_record,
    path_level,
    prepare,
    read,
    record_identifying_paths,
    record_level,
    redact,
    reduce,
    spill,
    to_json,
    validate,
    write,
)
from .views import glance, glance_table, parameters_table, tidy

__all__ = [
    "COLLECTION_SCHEMA",
    "CORE",
    "DEFAULT_IDENTIFYING",
    "DEFAULT_LEVEL",
    "FAIL_BYTES",
    "LEVELS",
    "PACKAGED_SCHEMAS",
    "SCHEMA",
    "WARN_BYTES",
    "WARN_ELEMENTS",
    "Collection",
    "EstimationError",
    "Issue",
    "Record",
    "Schemas",
    "__version__",
    "add_digest",
    "add_event",
    "add_test",
    "attachment",
    "attachment_path",
    "canonical_json",
    "check_digest",
    "core_digest",
    "count_elements",
    "decode_nonfinite",
    "fields_above",
    "from_linearmodels",
    "from_pyfixest",
    "from_statsmodels",
    "glance",
    "glance_table",
    "identifying_paths",
    "is_collection",
    "iter_members",
    "jsonschema_check",
    "level_marks",
    "levels_table",
    "load_schemas",
    "load_structure",
    "loads",
    "loads_collection",
    "main",
    "member_sha256",
    "new_collection",
    "new_member",
    "new_record",
    "parameters_table",
    "path_level",
    "prepare",
    "read",
    "read_collection",
    "record_identifying_paths",
    "record_level",
    "redact",
    "redact_collection",
    "reduce",
    "reduce_collection",
    "show",
    "spill",
    "table",
    "tidy",
    "to_json",
    "validate",
    "validate_collection",
    "write",
    "write_collection",
]

# Records and collections the public functions return print as a summary (estrec.display);
# they are dicts, so nothing else about them changes
from .display import Collection, Record, as_any, returning

for _name in (
    "new_record",
    "prepare",
    "read",
    "loads",
    "redact",
    "reduce",
    "add_digest",
    "add_test",
    "new_collection",
    "read_collection",
    "loads_collection",
    "redact_collection",
    "reduce_collection",
):
    globals()[_name] = returning(as_any)(globals()[_name])
del _name


@returning(as_any)
def from_pyfixest(fit, data, **kwargs):
    """The estrec record for a pyfixest fit (a dict of records for a multiple estimation).
    See `estrec.pyfixest`; needs pyfixest, which estrec does not install."""
    from .pyfixest import from_pyfixest as _from_pyfixest

    return _from_pyfixest(fit, data, **kwargs)


@returning(as_any)
def from_statsmodels(fit, data=None, **kwargs):
    """The estrec record for a statsmodels fit (OLS, WLS, GLS, GLM, Logit, Probit, Poisson,
    NegativeBinomial, ConditionalLogit). See
    `estrec.statsmodels`; needs statsmodels, which estrec does not install."""
    from .statsmodels import from_statsmodels as _from_statsmodels

    return _from_statsmodels(fit, data, **kwargs)


@returning(as_any)
def from_linearmodels(fit, data=None, **kwargs):
    """The estrec record for a linearmodels fit (PanelOLS, PooledOLS, AbsorbingLS, IV2SLS,
    IVLIML, IVGMM). See `estrec.linearmodels`; needs linearmodels, which estrec does not install."""
    from .linearmodels import from_linearmodels as _from_linearmodels

    return _from_linearmodels(fit, data, **kwargs)
