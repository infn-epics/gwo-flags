"""Flag camera video routes from DEVIL661.DBSta. This module never controls flag motion.

The GWO tree ends in the final mux (Monitor selector) that feeds SPIRICON:
input Linac from mux GWO01001, Acc. Inj from GWO19001, Acc. Ext from GWO19002.
The FL2 flags have two cameras on separate trees (CD-15 Table 1): V22 on the
EXT ACC tree (final input Acc. Ext), V12 on the INJ ACC tree (Acc. Inj). Each
gives two sources, "<flag> Ext" and "<flag> Inj", that send that camera to
SPIRICON; with the inj_* muxes configured both trees are switched.

ptli_muxes keys and their DEVIL661 elements: tt GWO18002, tr GWO15002,
area GWO19002, te GWO18003, inj_tt GWO18001, inj_tr GWO15001,
inj_area GWO19001, linac GWO01001.
"""
from .protocol import address_value

EXT_KEYS = {'tt', 'tr', 'area'}
INJ_KEYS = {'inj_tt', 'inj_tr', 'inj_area'}
OPTIONAL_KEYS = {'te', 'linac'}
SITE = {'tt': 4, 'tr': 15, 'area': 5, 'te': 19, 'inj_tt': 13, 'inj_tr': 9, 'inj_area': 20, 'linac': 12}

# The five pTLi flags of the Camera PV (CD-15 Table 1); each selects its Ext source.
CAMERAS = ('Off', 'FL2TT002', 'FL2TT001', 'FL2TR001', 'FL2TR002', 'FL2A2001')

# Single-camera sources: name -> (final mux input, path to it). Names are the
# flags of DEVIL661 FL1; cameras without a flag keep their V name.
_INJ_TT, _INJ_TR = ('inj_area', 1), ('inj_area', 2)
SINGLE = {
    'FL1TS001': ('Linac', [('linac', 1)]),
    'FL1L1001': ('Linac', [('linac', 2)]),
    'V11L1002': ('Linac', [('linac', 3)]),
    'FL1L2001': ('Linac', [('linac', 4)]),
    'FL1L2002': ('Linac', [('linac', 5)]),
    'BPFTM001': ('Linac', [('linac', 6)]),          # camera V11TM001
    'FL1TB001': ('Acc. Inj', [('inj_tt', 2), _INJ_TT]),
    'FL1TB002': ('Acc. Inj', [('inj_tt', 3), _INJ_TT]),
    'FL1TT001': ('Acc. Ext', [('tt', 3), ('area', 4)]),
    'FL1TT002': ('Acc. Ext', [('tt', 4), ('area', 4)]),
    'FL1TT003': ('Acc. Ext', [('tt', 5), ('area', 4)]),
    'FL1PL101': ('Acc. Ext', [('tt', 6), ('area', 4)]),
    'V11PL001': ('Acc. Ext', [('area', 6)]),
    'FL1TP001': ('Acc. Ext', [('te', 1), ('area', 5)]),
    'FL1TP002': ('Acc. Ext', [('te', 2), ('area', 5)]),
    'FL1TE001': ('Acc. Ext', [('te', 3), ('area', 5)]),
    'FL1TE002': ('Acc. Ext', [('te', 4), ('area', 5)]),
    'FL1TE003': ('Acc. Ext', [('te', 5), ('area', 5)]),
    'FL1EL101': ('Acc. Ext', [('te', 6), ('area', 5)]),
}
# Two-camera flags: (V22 camera on the EXT ACC tree, V12 camera on the INJ ACC tree).
# "<flag> Ext" sends V22 to SPIRICON, "<flag> Inj" V12; both monitors get their camera.
DUAL = {
    'FL2TT001': ([('tt', 1), ('area', 4)], [('inj_tt', 5), _INJ_TT]),
    'FL2TT002': ([('tt', 2), ('area', 4)], [('inj_tt', 4), _INJ_TT]),
    'FL2TL001': ([('tr', 1), ('area', 3)], [('inj_tr', 1), _INJ_TR]),
    'FL2TL002': ([('tr', 2), ('area', 3)], [('inj_tr', 2), _INJ_TR]),
    'FL2TR001': ([('tr', 3), ('area', 3)], [('inj_tr', 3), _INJ_TR]),
    'FL2TR002': ([('tr', 4), ('area', 3)], [('inj_tr', 4), _INJ_TR]),
    'FL2A1001': ([('tr', 5), ('area', 3)], [('inj_tr', 5), _INJ_TR]),
    'FL2A2001': ([('tr', 6), ('area', 3)], [('inj_tr', 6), _INJ_TR]),
}


def _layout(name):
    """(final input, path to SPIRICON, other tree path, its label) of a source."""
    if name in SINGLE:
        return SINGLE[name] + ([], '')
    flag, side = name.rsplit(' ', 1)
    ext, inj = DUAL[flag]
    return ('Acc. Ext', ext, inj, 'INJ') if side == 'Ext' else ('Acc. Inj', inj, ext, 'EXT')


ZONES = tuple((zone, tuple(n for flag in flags for n in ((flag+' Inj', flag+' Ext') if flag in DUAL else (flag,))))
              for zone, flags in (
    ('Linac', ('FL1TS001', 'FL1L1001', 'V11L1002', 'FL1L2001', 'FL1L2002', 'BPFTM001')),
    ('BTF', ('FL1TB001', 'FL1TB002')),
    ('TT', ('FL1TT001', 'FL1TT002', 'FL1TT003', 'FL2TT001', 'FL2TT002')),
    ('TL / TR', ('FL2TL001', 'FL2TL002', 'FL2TR001', 'FL2TR002')),
    ('Accumulator', ('FL2A1001', 'FL2A2001')),
    ('TP / PL', ('FL1TP001', 'FL1TP002', 'FL1PL101', 'V11PL001')),
    ('TE / EL', ('FL1TE001', 'FL1TE002', 'FL1TE003', 'FL1EL101')),
))
ZONE_NAMES = tuple(z for z, _ in ZONES)
ZONE_OF = {name: zone for zone, names in ZONES for name in names}
SOURCES = ('Off',) + tuple(name for _, names in ZONES for name in names)
assert len(SOURCES) == len(set(SOURCES)) == 1 + len(SINGLE) + 2*len(DUAL)


def camera_source(index):
    return 'Off' if index == 0 else CAMERAS[index] + ' Ext'


def camera_index(source):
    """Camera PV index of a source, -1 when it is not one of CAMERAS."""
    for index in range(len(CAMERAS)):
        if camera_source(index) == source:
            return index
    return -1


def routes(muxes, monitor_address, final_channels, *, simulate=False):
    """Every source whose muxes are configured: name -> [(address, channel), ...].

    final_channels maps the Monitor inputs Linac, Acc. Inj and Acc. Ext to
    their channels on the final mux at monitor_address.
    """
    if not muxes:
        if not simulate:
            return None
        muxes = SITE
    keys = set(muxes) if isinstance(muxes, dict) else set()
    inj = keys & INJ_KEYS
    if not EXT_KEYS <= keys or inj not in (set(), INJ_KEYS) or keys - EXT_KEYS - INJ_KEYS - OPTIONAL_KEYS:
        raise ValueError('ptli_muxes requires tt, tr and area slave addresses, optionally te, linac '
                         'and all of inj_tt, inj_tr and inj_area')
    addresses = {n: address_value(a) for n, a in muxes.items()}
    if len({*addresses.values(), monitor_address}) != len(addresses) + 1:
        raise ValueError('Video leaf, area and final mux addresses must be distinct')
    result = {'Off': [(monitor_address, 0)]}
    for name in SOURCES[1:]:
        final, path, other, _ = _layout(name)
        if any(key not in addresses for key, _ in path):
            continue
        steps = [(addresses[k], c) for k, c in path] + [(monitor_address, final_channels[final])]
        if all(key in addresses for key, _ in other):
            steps += [(addresses[k], c) for k, c in other]
        result[name] = steps
    return result


def final_input(name):
    return _layout(name)[0] if name in ZONE_OF else None


def actual_source(route_map, channels):
    """The source whose whole route the muxes show, 'Off', or None."""
    if route_map is None:
        return None
    for name, route in route_map.items():
        if all(channels.get(address) == channel for address, channel in route):
            return name
    return None


def describe(route_map, name):
    if route_map is None:
        return 'Video routing not configured'
    if name is None:
        return 'No complete video route to analyzer'
    steps = [f'{a}/{c}' for a, c in route_map[name]]
    if name == 'Off':
        return steps[0]
    _, path, _, label = _layout(name)
    split = len(path) + 1
    text = ' -> '.join(steps[:split])
    return text + f', {label} ' + ' -> '.join(steps[split:]) if steps[split:] else text
