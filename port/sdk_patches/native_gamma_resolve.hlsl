// CH2K8 unscaled 1280x720 gamma render-target resolve.
// The host validates the exact source, tiling, channel swap and endian mode.
cbuffer ResolveConstants : register(b0) {
  uint edramInfo;
  uint coordinates;
  uint destInfo;
  uint destCoordinates;
  uint destBase;
};

Texture2D<float4> color : register(t0);
RWBuffer<uint> destination : register(u0);

uint EncodeGamma(float value) {
  precise float scaled;
  uint offset;
  if (value >= 128.0f / 1023.0f) {
    bool upper = value >= 512.0f / 1023.0f;
    scaled = value * (upper ? 127.875f : 255.75f);
    offset = upper ? 128 : 64;
  } else {
    bool upper = value >= 64.0f / 1023.0f;
    scaled = value * (upper ? 511.5f : 1023.0f);
    offset = upper ? 32 : 0;
  }
  return uint(scaled) + offset;
}

uint TiledAddress(uint x, uint y) {
  // Specialize the stock 2D Xbox tiled address for 32-bit blocks and a
  // 40-tile destination pitch. The within-tile offset stays below 512.
  uint macro = ((x >> 5) + (y >> 5) * 40) << 12;
  uint micro = ((x & 7) + ((y & 14) << 2)) << 2;
  uint offset = ((micro & ~15u) << 1) + (micro & 15) + ((y & 1) << 4);
  return macro + ((y & 16) << 7) + ((offset & 448) << 2) +
         ((((y & 8) >> 2) + (x >> 3)) & 3) * 64 + (offset & 63);
}

[numthreads(40, 16, 1)]
void main(uint3 tid : SV_DispatchThreadID) {
  float4 rgba = color.Load(int3(tid.xy, 0));
  uint alpha = uint(mad(rgba.a, 255.0f, 0.5f));
  // The red/blue exchange and byte reversal rotate the packed RGBA word by 8.
  uint packed = alpha | (EncodeGamma(rgba.r) << 8) |
                (EncodeGamma(rgba.g) << 16) | (EncodeGamma(rgba.b) << 24);
  destination[(destBase + TiledAddress(tid.x, tid.y)) >> 2] = packed;
}
