"""Canonical sidecar file names; using only current .cadlink/.structdata suffixes."""
from pathlib import Path

APP_NAME = 'CAD–SAP Link'
VERSION = '11.0-dev'
GEOMETRY_SUFFIX = '.cadlink.json'
STRUCTURAL_SUFFIX = '.structdata.json'

class SidecarConflict(ValueError):
    """Reserved for corrupt association handling."""

def geometry_path(sdb):
    return Path(sdb).with_suffix(GEOMETRY_SUFFIX)

def structure_path(sdb):
    return Path(sdb).with_suffix(STRUCTURAL_SUFFIX)

def geometry_candidates(sdb):
    return (geometry_path(sdb),)

def structure_candidates(sdb):
    return (structure_path(sdb),)

def any_geometry_file(sdb):
    return geometry_path(sdb).exists()

def any_structure_file(sdb):
    return structure_path(sdb).exists()

def destination_occupied(sdb):
    return Path(sdb).exists() or any_geometry_file(sdb) or any_structure_file(sdb)

CAD_SOURCES = {
    '.sldprt': {'id': 'solidworks', 'name': 'SOLIDWORKS', 'implemented': True},
    '.ipt': {'id': 'inventor', 'name': 'Autodesk Inventor', 'implemented': False},
}

def classify_source(path):
    return CAD_SOURCES.get(Path(path).suffix.lower())

def require_supported_source(path):
    entry = classify_source(path)
    if entry is None:
        raise ValueError('Formato CAD no reconocido. Selecciona un .SLDPRT.')
    if not entry['implemented']:
        raise NotImplementedError('Inventor (.IPT) aún no dispone de lector: no se permitirá sincronizarlo.')
    return entry
