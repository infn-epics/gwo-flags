"""pTLi video routes from DEVIL661.DBSta. This module never controls flag motion."""
from .protocol import address_value

CAMERAS = ('Off', 'FL2TT002', 'FL2TT001', 'FL2TR001', 'FL2TR002')


def routes(muxes, monitor_address, monitor_channel, *, simulate=False):
    if not muxes:
        if not simulate:
            return None
        muxes = {'tt': 4, 'tr': 15, 'area': 5}
    if not isinstance(muxes, dict) or set(muxes) != {'tt', 'tr', 'area'}:
        raise ValueError('ptli_muxes requires tt, tr and area slave addresses')
    tt, tr, area = (address_value(muxes[n]) for n in ('tt', 'tr', 'area'))
    if len({tt, tr, area, monitor_address}) != 4:
        raise ValueError('pTLi leaf, area and final mux addresses must be distinct')
    return {
        'Off': [(monitor_address, 0)],
        'FL2TT002': [(tt, 2), (area, 4), (monitor_address, monitor_channel)],
        'FL2TT001': [(tt, 1), (area, 4), (monitor_address, monitor_channel)],
        'FL2TR001': [(tr, 3), (area, 3), (monitor_address, monitor_channel)],
        'FL2TR002': [(tr, 4), (area, 3), (monitor_address, monitor_channel)],
    }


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
    return ' -> '.join(f'{a}/{c}' for a, c in route_map[CAMERAS[index]])
