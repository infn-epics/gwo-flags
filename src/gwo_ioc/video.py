"""pTLi video routes from DEVIL661.DBSta. This module never controls flag motion.

Each flag has two cameras on separate mux trees (CD-15 Table 1): V22 feeds the
EXT ACC monitor and, through the final mux, SPIRICON; V12 feeds the INJ ACC
monitor. With the inj_* muxes configured a selection switches both trees.
"""
from .protocol import address_value

EXT_KEYS = {'tt', 'tr', 'area'}
INJ_KEYS = {'inj_tt', 'inj_tr', 'inj_area'}
CAMERAS = ('Off', 'FL2TT002', 'FL2TT001', 'FL2TR001', 'FL2TR002', 'FL2A2001')


def routes(muxes, monitor_address, monitor_channel, *, simulate=False):
    if not muxes:
        if not simulate:
            return None
        muxes = {'tt': 4, 'tr': 15, 'area': 5}
    if not isinstance(muxes, dict) or set(muxes) not in (EXT_KEYS, EXT_KEYS | INJ_KEYS):
        raise ValueError('ptli_muxes requires tt, tr and area slave addresses, and optionally all of inj_tt, inj_tr and inj_area')
    addresses = {n: address_value(a) for n, a in muxes.items()}
    tt, tr, area = (addresses[n] for n in ('tt', 'tr', 'area'))
    if len({*addresses.values(), monitor_address}) != len(addresses) + 1:
        raise ValueError('pTLi leaf, area and final mux addresses must be distinct')
    result = {
        'Off': [(monitor_address, 0)],
        'FL2TT002': [(tt, 2), (area, 4), (monitor_address, monitor_channel)],
        'FL2TT001': [(tt, 1), (area, 4), (monitor_address, monitor_channel)],
        'FL2TR001': [(tr, 3), (area, 3), (monitor_address, monitor_channel)],
        'FL2TR002': [(tr, 4), (area, 3), (monitor_address, monitor_channel)],
        'FL2A2001': [(tr, 6), (area, 3), (monitor_address, monitor_channel)],
    }
    if 'inj_area' in addresses:
        tt, tr, area = (addresses[n] for n in ('inj_tt', 'inj_tr', 'inj_area'))
        result['FL2TT002'] += [(tt, 4), (area, 1)]
        result['FL2TT001'] += [(tt, 5), (area, 1)]
        result['FL2TR001'] += [(tr, 3), (area, 2)]
        result['FL2TR002'] += [(tr, 4), (area, 2)]
        result['FL2A2001'] += [(tr, 6), (area, 2)]
    return result


def actual_selection(route_map, channels):
    if route_map is None:
        return -1
    for index, name in enumerate(CAMERAS):
        if all(channels.get(address) == channel for address, channel in route_map[name]):
            return index
    return -1


def describe(route_map, index):
    if route_map is None:
        return 'pTLi routing not configured'
    if index < 0:
        return 'No complete pTLi route to analyzer'
    steps = [f'{a}/{c}' for a, c in route_map[CAMERAS[index]]]
    text = ' -> '.join(steps[:3])
    return text + ', INJ ' + ' -> '.join(steps[3:]) if steps[3:] else text
