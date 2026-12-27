#!/usr/bin/env python3
"""Validate every master template; exit 1 if any fails (reject publish)."""
import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(__file__),"..","kodra-core","server"))
from template_engine import load_manifests, validate_template
bad=0
for m in load_manifests():
    errs=validate_template(m["_dir"])
    print(m["id"], "OK" if not errs else "FAIL "+"; ".join(errs))
    bad+=bool(errs)
sys.exit(1 if bad else 0)
