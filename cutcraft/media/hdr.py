"""HDR -> SDR handling shared by ingest (proxy/thumbnail) and the renderer (final export)."""
from __future__ import annotations

from ..core.schemas import MediaAsset

# zimg linearise -> BT.709 primaries -> Hable tone-map -> BT.709 SDR (needs the zscale + tonemap filters).
TONE_MAP = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
SDR_TAGS = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]


def tone_map_filter(asset: MediaAsset, *, use_proxy: bool = False) -> str:
    """Filter chain for an HDR source; empty for SDR or when reading an already tone-mapped proxy."""
    return TONE_MAP if asset.is_hdr and not use_proxy else ""
