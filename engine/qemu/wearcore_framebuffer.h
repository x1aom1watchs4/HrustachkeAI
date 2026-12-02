#ifndef WEARCORE_FRAMEBUFFER_H
#define WEARCORE_FRAMEBUFFER_H

#include <stdint.h>

#define WEARCORE_FB_MAGIC 0x57434642u
#define WEARCORE_FB_HEADER_SIZE 32u
#define WEARCORE_FB_CAPACITY (8u * 1024u * 1024u)
#define WEARCORE_FB_PIXEL_FORMAT_BGRA8888 1u

typedef struct WCFBSharedHeader {
    uint32_t magic;
    uint32_t width;
    uint32_t height;
    uint32_t stride;
    uint32_t pixel_format;
    uint32_t reserved;
    volatile uint64_t sequence;
} WCFBSharedHeader;

#endif
