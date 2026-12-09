#version 450
// The test image of vk-nonce-present.c, computed on the GPU: the same integers as pixel_hash().
layout(push_constant) uniform Push {
    uint nonce;
    uint bgra; // 1 when the swapchain stores B, G, R, A in bytes 0 to 3
} push;
// R8G8B8A8_UINT render target, copied byte for byte into the swapchain image.
layout(location = 0) out uvec4 color;

uint mix32(uint v)
{
    v ^= v >> 16;
    v *= 0x7feb352du;
    v ^= v >> 15;
    v *= 0x846ca68bu;
    v ^= v >> 16;
    return v;
}

void main()
{
    uint x = uint(gl_FragCoord.x);
    uint y = uint(gl_FragCoord.y);
    uint h = mix32(mix32((y << 8) | x) ^ push.nonce);
    uvec3 rgb = uvec3(h & 0xffu, (h >> 8) & 0xffu, (h >> 16) & 0xffu);
    color = push.bgra != 0u ? uvec4(rgb.b, rgb.g, rgb.r, 255u) : uvec4(rgb, 255u);
}
