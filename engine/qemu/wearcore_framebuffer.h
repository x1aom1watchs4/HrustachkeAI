#ifndef WEARCORE_FRAMEBUFFER_H
#define WEARCORE_FRAMEBUFFER_H

#include <stddef.h>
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

#if defined(__cplusplus)
static_assert(sizeof(WCFBSharedHeader) == WEARCORE_FB_HEADER_SIZE,
              "WearCore framebuffer header ABI size changed");
static_assert(offsetof(WCFBSharedHeader, sequence) == 24,
              "WearCore framebuffer sequence offset changed");
#else
_Static_assert(sizeof(WCFBSharedHeader) == WEARCORE_FB_HEADER_SIZE,
               "WearCore framebuffer header ABI size changed");
_Static_assert(offsetof(WCFBSharedHeader, sequence) == 24,
               "WearCore framebuffer sequence offset changed");
#endif

#endif
