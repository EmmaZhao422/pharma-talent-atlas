"""ATS adapters. ``ADAPTERS`` maps the registry's ``ats`` value to an adapter class."""

from __future__ import annotations

from talent_atlas.adapters.base import Adapter, AdapterConfigError
from talent_atlas.adapters.eightfold import EightfoldAdapter
from talent_atlas.adapters.greenhouse import GreenhouseAdapter
from talent_atlas.adapters.icims import IcimsAdapter
from talent_atlas.adapters.jsonld import JsonLdAdapter
from talent_atlas.adapters.lever import LeverAdapter
from talent_atlas.adapters.phenom import PhenomAdapter
from talent_atlas.adapters.smartrecruiters import SmartRecruitersAdapter
from talent_atlas.adapters.successfactors import SuccessFactorsAdapter
from talent_atlas.adapters.workday import WorkdayAdapter

ADAPTERS: dict[str, type[Adapter]] = {
    cls.name: cls
    for cls in (
        WorkdayAdapter,
        GreenhouseAdapter,
        LeverAdapter,
        SmartRecruitersAdapter,
        EightfoldAdapter,
        JsonLdAdapter,
        PhenomAdapter,
        SuccessFactorsAdapter,
        IcimsAdapter,
    )
}


def get_adapter_class(ats: str) -> type[Adapter]:
    try:
        return ADAPTERS[ats]
    except KeyError:
        raise AdapterConfigError(f"no adapter named {ats!r}; known: {sorted(ADAPTERS)}") from None


__all__ = ["ADAPTERS", "Adapter", "AdapterConfigError", "get_adapter_class"]
