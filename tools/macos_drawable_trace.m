// Opt-in companion for the private macOS drive test. See docs/macos.md.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>

#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#ifdef FH1_TRACE_PRESENT_STAGES
extern void traceDrawableStages(id<CAMetalDrawable> drawable, uint64_t serial);
#endif

static FILE *trace;
static atomic_uint_fast64_t sequence;
static id<CAMetalDrawable> (*originalNextDrawable)(CAMetalLayer *, SEL);

static void recordEvent(const char *event, uint64_t serial, uintptr_t layer, NSUInteger width,
                        NSUInteger height, double presented, double nextDrawableMs, double begin) {
    struct timespec wall;
    clock_gettime(CLOCK_REALTIME, &wall);
    double host = CACurrentMediaTime();
    fprintf(trace, "%s,%llu,%llx,%lu,%lu,%lld.%09ld,%.9f,%.9f,%.6f,%.9f\n",
            event, (unsigned long long)serial, (unsigned long long)layer,
            (unsigned long)width, (unsigned long)height, (long long)wall.tv_sec, wall.tv_nsec,
            host, presented, nextDrawableMs, begin);
}

static id<CAMetalDrawable> tracedNextDrawable(CAMetalLayer *layer, SEL selector) {
    double begin = CACurrentMediaTime();
    id<CAMetalDrawable> drawable = originalNextDrawable(layer, selector);
    double elapsedMs = 1000 * (CACurrentMediaTime() - begin);
    uint64_t serial = atomic_fetch_add_explicit(&sequence, 1, memory_order_relaxed);
    uintptr_t layerID = (uintptr_t)(__bridge void *)layer;
    if (!drawable) {
        CGSize size = layer.drawableSize;
        recordEvent("nil", serial, layerID, (NSUInteger)size.width, (NSUInteger)size.height, 0, elapsedMs, begin);
        return nil;
    }
#ifdef FH1_TRACE_PRESENT_STAGES
    traceDrawableStages(drawable, serial);
#endif
    NSUInteger width = drawable.texture.width, height = drawable.texture.height;
    recordEvent("acquired", serial, layerID, width, height, 0, elapsedMs, begin);
    // Avoid retaining the drawable in its own handler. Metal supplies it at callback time.
    [drawable addPresentedHandler:^(id<MTLDrawable> shown) {
        recordEvent("callback", serial, layerID, width, height, shown.presentedTime, 0, 0);
    }];
    return drawable;
}

__attribute__((constructor))
static void startDrawableTrace(void) {
    const char *path = getenv("FORZA_DRAWABLE_TRACE");
    if (!path || path[0] != '/') return;
    @autoreleasepool {
        if (![NSBundle.mainBundle.bundleIdentifier isEqualToString:@"org.forzahorizon.reimagined.local.game"])
            return;
        Method next = class_getInstanceMethod(CAMetalLayer.class, @selector(nextDrawable));
        if (!next) return;
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0) { perror("FORZA_DRAWABLE_TRACE"); return; }
        trace = fdopen(fd, "w");
        if (!trace) { close(fd); return; }
        setvbuf(trace, NULL, _IOLBF, 0);
        fputs("event,serial,layer,width,height,epoch,host,presented,next_drawable_ms,next_drawable_begin_host\n", trace);
        originalNextDrawable = (typeof(originalNextDrawable))method_getImplementation(next);
        method_setImplementation(next, (IMP)tracedNextDrawable);
    }
}
