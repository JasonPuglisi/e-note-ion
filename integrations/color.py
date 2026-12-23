# integrations/color.py
#
# Shared color utilities: map colors to the nearest Vestaboard color square tag.
#
# - hex_to_color_tag(): map a hex color string (#RRGGBB / #RRGGBBAA) to a tag
# - dominant_color_tag(): derive the dominant color from image bytes
# - fetch_cover_color(): fetch an image URL and return its dominant color tag
#
# Used by: integrations/calendar.py (ICS/CalDAV calendar colors),
#          integrations/discogs.py (album art).
#
# Color extraction approach:
#   1. Decode the image with Pillow, convert to RGB, and resize to at most
#      _SAMPLE_SIZE×_SAMPLE_SIZE pixels (preserving aspect ratio) for fast
#      clustering.
#   2. Filter out near-white (all channels > 230), near-black (all channels
#      < 25), and dark shadow pixels (BT.601 luminance < 40) — these are
#      background/border artifacts that skew the result.
#   3. Convert filtered pixels to Oklab (a perceptually uniform color space)
#      and run k-means++ clustering (k=3). Euclidean distance in Oklab is
#      perceptually uniform, which gives better cluster shapes than sRGB.
#   4. Score clusters by population × chroma (C = √(a² + b²)). Chromatic
#      clusters (C ≥ _CHROMA_THRESHOLD) are preferred; if none exist, the
#      largest achromatic cluster wins.
#   5. Convert the winning centroid to OKLCH. If chroma is below
#      _CHROMA_THRESHOLD, map to [W] or [K] by Oklab lightness. Otherwise
#      find the nearest entry in _CHROMATIC_PALETTE by circular OKLCH hue
#      distance.
#
# If the image cannot be decoded, the request fails, or all pixels are
# filtered, the caller-supplied fallback tag is returned instead.

import io
import logging
import math
import random
from contextlib import closing

import requests
import urllib3
from PIL import Image

from integrations.http import fetch_with_retry, redact, user_agent

logger = logging.getLogger(__name__)

# OKLCH hue angles (degrees) for the 6 chromatic Vestaboard color squares.
# Defined in Oklab/OKLCH space (perceptually uniform hue).
# Matching is by circular hue distance; [W] and [K] are handled separately.
_CHROMATIC_PALETTE: list[tuple[float, str]] = [
  (27.0, '[R]'),  # red
  (55.0, '[O]'),  # orange
  (110.0, '[Y]'),  # yellow
  (142.0, '[G]'),  # green
  (264.0, '[B]'),  # blue
  (307.0, '[V]'),  # violet
]

# Image is resized to at most this dimension on each side before clustering.
# 100×100 = 10 k pixels — enough color information, fast to cluster.
_SAMPLE_SIZE = 100

# Maximum image size to read (bytes). Cover art thumbnails are well under
# 500 KB; this guards against unexpectedly large redirect targets.
# Sized for legitimate cover art with a lot of headroom, not as a security
# control. Measured against a real Discogs collection: 30 covers, median 90 KB,
# largest 153 KB — so this is ~50x the observed maximum.
#
# It used to do double duty as the decompression-bomb defence, which is what
# kept it at 2 MB. _MAX_IMAGE_PIXELS now handles that on the decoded size, so
# this only has to bound bandwidth and memory for the raw download, and can be
# generous enough that a higher-resolution source never silently degrades.
_MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB

# Ceiling on decoded pixels, independent of the byte cap above. The byte cap
# bounds the download; it does not bound the decode. A highly compressed 2 MB
# PNG can sit under it and still expand to Pillow's ~89 Mpx default limit,
# which is roughly 268 MB of RGB — an OOM on Raspberry-Pi-class hardware.
#
# The image is thumbnailed to _SAMPLE_SIZE immediately, so nothing here needs
# real resolution. 16 Mpx is far beyond any cover art and still well under
# Pillow's default. Checked explicitly against the lazily-parsed header rather
# than via Image.MAX_IMAGE_PIXELS, which only warns at its limit and raises at
# twice it. (#594)
_MAX_IMAGE_PIXELS = 16_000_000

# Pixel brightness thresholds for background filtering (sRGB 0–255 scale).
_NEAR_WHITE = 230  # all channels above this → skip
_NEAR_BLACK = 25  # all channels below this → skip
_DARK_LUM_FLOOR = 40  # ITU-R BT.601 luminance below this → skip

# Oklab chroma (C = √(a² + b²)) below which a color is considered achromatic.
# Pure greys have C ≈ 0; vivid saturated colors have C ≈ 0.1–0.3.
_CHROMA_THRESHOLD = 0.05

# Oklab lightness above which achromatic colors map to [W]; below maps to [K].
# Calibrated to match the perceptual midpoint of the sRGB grey ramp (~128/255).
_WHITE_L_THRESHOLD = 0.595

# k-means parameters.
_KMEANS_K = 3
_KMEANS_MAX_ITER = 20

# Known Discogs placeholder image indicators.
_PLACEHOLDER_SUFFIXES = ('spacer.gif', 'placeholder.gif')


def _srgb_to_linear(c: int) -> float:
  """Convert a single sRGB channel value (0–255) to linear light (0–1)."""
  f = c / 255.0
  if f <= 0.04045:
    return f / 12.92
  return ((f + 0.055) / 1.055) ** 2.4


def _rgb_to_oklab(r: int, g: int, b: int) -> tuple[float, float, float]:
  """Convert sRGB (0–255) to Oklab (L, a, b).

  Uses the exact matrix coefficients from Björn Ottosson's Oklab spec.
  Euclidean distance in this space is perceptually uniform.
  """
  r_lin = _srgb_to_linear(r)
  g_lin = _srgb_to_linear(g)
  b_lin = _srgb_to_linear(b)

  lms_l = 0.4122214708 * r_lin + 0.5363325363 * g_lin + 0.0514459929 * b_lin
  lms_m = 0.2119034982 * r_lin + 0.6806995451 * g_lin + 0.1073969566 * b_lin
  lms_s = 0.0883024619 * r_lin + 0.2817188376 * g_lin + 0.6299787005 * b_lin

  l_ = math.cbrt(lms_l)
  m_ = math.cbrt(lms_m)
  s_ = math.cbrt(lms_s)

  L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
  a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
  b_out = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_

  return L, a, b_out


def _kmeans_dominant(pixels: list[tuple[float, float, float]], seed: bytes) -> tuple[float, float, float]:
  """Return the centroid of the best-scoring k-means cluster in Oklab space.

  Uses k-means++ initialization then iterates until convergence or
  _KMEANS_MAX_ITER. Scores clusters by population × chroma; chromatic
  clusters (C ≥ _CHROMA_THRESHOLD) are preferred over achromatic ones.
  Falls back to a simple average when there are too few distinct pixels.
  """
  k = _KMEANS_K

  if len(pixels) <= k:
    n = len(pixels)
    return (
      sum(p[0] for p in pixels) / n,
      sum(p[1] for p in pixels) / n,
      sum(p[2] for p in pixels) / n,
    )

  # k-means++ initialization: spread starting centroids across the color space.
  # Use the sampled RGB bytes so a cover always produces the same clusters, independent of other callers.
  rng = random.Random(seed)  # nosec B311  # deterministic centroid selection
  first = rng.choice(pixels)
  centroids: list[tuple[float, float, float]] = [first]

  for _ in range(k - 1):
    dists = [min((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2 for c in centroids) for p in pixels]
    total = sum(dists)
    if total == 0:
      break
    threshold = rng.random() * total
    cumulative = 0.0
    for p, d in zip(pixels, dists):
      cumulative += d
      if cumulative >= threshold:
        centroids.append(p)
        break

  # Pad with duplicates if initialization produced fewer than k centroids.
  while len(centroids) < k:
    centroids.append(centroids[-1])

  # Iterate: assign → update → check convergence.
  assignments: list[list[tuple[float, float, float]]] = [[] for _ in range(k)]
  for _ in range(_KMEANS_MAX_ITER):
    new_assignments: list[list[tuple[float, float, float]]] = [[] for _ in range(k)]
    for p in pixels:
      nearest = min(
        range(k),
        key=lambda i: (p[0] - centroids[i][0]) ** 2 + (p[1] - centroids[i][1]) ** 2 + (p[2] - centroids[i][2]) ** 2,
      )
      new_assignments[nearest].append(p)

    changed = False
    for i, cluster in enumerate(new_assignments):
      if not cluster:
        continue
      n = len(cluster)
      nc: tuple[float, float, float] = (
        sum(p[0] for p in cluster) / n,
        sum(p[1] for p in cluster) / n,
        sum(p[2] for p in cluster) / n,
      )
      if nc != centroids[i]:
        changed = True
        centroids[i] = nc

    assignments = new_assignments
    if not changed:
      break

  # Score clusters: prefer chromatic (C ≥ threshold) by population × chroma.
  # If no chromatic cluster exists, fall back to the largest cluster.
  def _chroma(c: tuple[float, float, float]) -> float:
    return math.sqrt(c[1] ** 2 + c[2] ** 2)

  chromatic = [
    (len(assignments[i]), _chroma(centroids[i]), centroids[i])
    for i in range(k)
    if assignments[i] and _chroma(centroids[i]) >= _CHROMA_THRESHOLD
  ]

  if chromatic:
    return max(chromatic, key=lambda t: t[0] * t[1])[2]

  # No chromatic cluster — return the largest achromatic centroid.
  largest = max(range(k), key=lambda i: len(assignments[i]))
  return centroids[largest]


def _oklab_to_tag(L: float, a: float, b: float) -> str:
  """Classify an Oklab color as the nearest Vestaboard color tag.

  Computes OKLCH chroma from the (a, b) components. Achromatic colors
  (chroma < _CHROMA_THRESHOLD) map to [W] or [K] by lightness; chromatic
  colors map to the nearest _CHROMATIC_PALETTE entry by circular hue distance.
  """
  chroma = math.sqrt(a**2 + b**2)

  if chroma < _CHROMA_THRESHOLD:
    tag = '[W]' if L >= _WHITE_L_THRESHOLD else '[K]'
    logger.debug('color: Oklab L=%.3f C=%.3f → achromatic %s', L, chroma, tag)
  else:
    hue = math.degrees(math.atan2(b, a)) % 360
    tag = min(
      _CHROMATIC_PALETTE,
      key=lambda entry: min(abs(entry[0] - hue), 360 - abs(entry[0] - hue)),
    )[1]
    logger.debug('color: Oklab L=%.3f C=%.3f hue=%.1f° → %s', L, chroma, hue, tag)

  return tag


def hex_to_color_tag(hex_color: str) -> str:
  """Return the nearest Vestaboard color tag for a hex color string.

  Accepts ``#RRGGBB`` or ``#RRGGBBAA`` (Apple's format — alpha is ignored).
  Converts to Oklab and classifies via OKLCH hue/chroma/lightness.
  """
  hex_color = hex_color.strip().lstrip('#')
  r = int(hex_color[0:2], 16)
  g = int(hex_color[2:4], 16)
  b = int(hex_color[4:6], 16)
  L, a, b_val = _rgb_to_oklab(r, g, b)
  return _oklab_to_tag(L, a, b_val)


def dominant_color_tag(image_bytes: bytes, *, fallback: str = '[Y]') -> str:
  """Return the Vestaboard color tag for the dominant color in the image.

  Args:
    image_bytes: Raw image bytes (JPEG, PNG, etc.).
    fallback:    Tag to return when extraction fails or all pixels are filtered.

  Returns:
    A color tag string like '[R]', '[B]', etc.
  """
  try:
    # Image.open() is lazy: it parses the header and stops. Checking .size here
    # rejects an oversized image before .convert() forces the full decode.
    #
    # Pillow's own MAX_IMAGE_PIXELS is not enough on its own — it only emits a
    # DecompressionBombWarning at the limit and raises at *twice* it, so an
    # image between those bounds decodes anyway. An explicit check is also
    # cheaper to reason about than mutating a global. (#594)
    img = Image.open(io.BytesIO(image_bytes))
    pixels = img.size[0] * img.size[1]
    if pixels > _MAX_IMAGE_PIXELS:
      logger.debug('color: image too large to decode (%d pixels > %d)', pixels, _MAX_IMAGE_PIXELS)
      return fallback
    img = img.convert('RGB')
  except Exception as e:
    logger.debug('color: image decode failed — %s', e)
    return fallback

  # Resize to at most _SAMPLE_SIZE×_SAMPLE_SIZE for fast clustering.
  img.thumbnail((_SAMPLE_SIZE, _SAMPLE_SIZE), Image.Resampling.LANCZOS)

  raw = img.tobytes()
  # RGB: 3 bytes per pixel.
  srgb_pixels = [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]

  # Filter near-white, near-black, and dark shadow pixels.
  # The luminance floor catches dark pixels (e.g. face shadows on a black cover)
  # that pass the per-channel near-black check but are visually indistinguishable
  # from black and skew hue detection with their slight warm undertones.
  filtered = [
    (r, g, b)
    for r, g, b in srgb_pixels
    if not (r > _NEAR_WHITE and g > _NEAR_WHITE and b > _NEAR_WHITE)
    and not (r < _NEAR_BLACK and g < _NEAR_BLACK and b < _NEAR_BLACK)
    and (r * 299 + g * 587 + b * 114) // 1000 >= _DARK_LUM_FLOOR
  ]

  if not filtered:
    logger.debug('color: all pixels filtered (near-white/black); using fallback %s', fallback)
    return fallback

  # Convert filtered pixels to Oklab for perceptually-uniform clustering.
  oklab_pixels = [_rgb_to_oklab(r, g, b) for r, g, b in filtered]

  # Find dominant color via k-means in Oklab, scored by population × chroma.
  L, a, b_val = _kmeans_dominant(oklab_pixels, raw)

  return _oklab_to_tag(L, a, b_val)


def fetch_cover_color(url: str, *, fallback: str = '[Y]') -> str:
  """Fetch an image from *url* and return its dominant Vestaboard color tag.

  Detects Discogs placeholder images and returns *fallback* immediately.
  Caps the response body at _MAX_IMAGE_BYTES and applies a 5 s timeout.
  Returns *fallback* on any network or decode error.

  Args:
    url:      HTTP(S) URL of the cover art image.
    fallback: Tag to return on failure or placeholder detection.

  Returns:
    A color tag string like '[R]', '[B]', etc.
  """
  # Detect placeholder URLs before making a request.
  lower_path = url.lower().split('?')[0]
  if any(lower_path.endswith(suffix) for suffix in _PLACEHOLDER_SUFFIXES):
    logger.debug('color: placeholder URL detected, skipping (%s)', url)
    return fallback

  # Also skip inline data URIs.
  if url.startswith('data:'):
    logger.debug('color: data URI skipped')
    return fallback

  try:
    r = fetch_with_retry(
      'GET',
      url,
      headers={'User-Agent': user_agent()},
      timeout=5,
      stream=True,
    )
    with closing(r):
      r.raise_for_status()

      # Guard against GIF placeholders served from non-placeholder URLs.
      content_type = r.headers.get('Content-Type', '')
      if 'image/gif' in content_type:
        logger.debug('color: GIF response skipped (likely placeholder)')
        return fallback

      # Read one byte past the cap so an oversized body is *detected* rather than
      # silently truncated. A truncated image fails to decode and falls back,
      # which looks identical to a corrupt image — there was no way to tell that
      # a size limit was the cause.
      image_bytes = r.raw.read(_MAX_IMAGE_BYTES + 1)
      if len(image_bytes) > _MAX_IMAGE_BYTES:
        logger.debug('color: image exceeds %d bytes, skipping (%s)', _MAX_IMAGE_BYTES, redact(url))
        return fallback
  except (requests.RequestException, urllib3.exceptions.HTTPError) as e:
    logger.debug('color: image fetch failed — %s', redact(str(e)))
    return fallback

  tag = dominant_color_tag(image_bytes, fallback=fallback)

  # [K] (black) is invisible on a black board (the default). Substitute [W]
  # so the color square is always visible. When board_color config is added
  # (#287), read it here and skip this substitution for white boards (where
  # [W] should instead be swapped to [K]).
  if tag == '[K]':
    logger.debug('color: substituting [K] → [W] for black board visibility')
    tag = '[W]'

  return tag
