// Diagnostic companion for the installed game's MoltenVK presentation path. MoltenVK
// calls the drawable's present method inside the presentation buffer's scheduled handler.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <unistd.h>

static FILE *events;
static char serialKey, commitKey;
static void (*commitBuffer)(id, SEL);
static atomic_uint_fast64_t nextHandler = 1;
static _Thread_local uint64_t activeHandler;
static _Thread_local CFTimeInterval activeHandlerStart;
static void (*addScheduled)(id, SEL, MTLCommandBufferHandler);
static void (*present)(id, SEL);
static void (*presentAtTime)(id, SEL, CFTimeInterval);
static void (*presentAfterDuration)(id, SEL, CFTimeInterval);

static void traceCommit(id object, SEL selector) {
    if (objc_getAssociatedObject(object, &commitKey)) {
        objc_setAssociatedObject(object, &commitKey, @(CACurrentMediaTime()), OBJC_ASSOCIATION_RETAIN);
    }
    commitBuffer(object, selector);
}

static void traceScheduled(id object, SEL selector, MTLCommandBufferHandler handler) {
    objc_setAssociatedObject(object, &commitKey, @0, OBJC_ASSOCIATION_RETAIN);
    uint64_t token = atomic_fetch_add_explicit(&nextHandler, 1, memory_order_relaxed);
    [(id<MTLCommandBuffer>)object addCompletedHandler:^(id<MTLCommandBuffer> buffer) {
        if (buffer.status == MTLCommandBufferStatusCompleted && buffer.GPUEndTime > 0) {
            fprintf(events, "gpu,%llu,,%.9f,,,\n", (unsigned long long)token, buffer.GPUEndTime);
        }
    }];
    addScheduled(object, selector, ^(id<MTLCommandBuffer> buffer) {
        uint64_t previous = activeHandler;
        CFTimeInterval previousStart = activeHandlerStart;
        activeHandlerStart = CACurrentMediaTime();
        activeHandler = token;
        handler(buffer);
        activeHandler = previous;
        activeHandlerStart = previousStart;
        double committed = [objc_getAssociatedObject(buffer, &commitKey) doubleValue];
        if (committed > 0) {
            fprintf(events, "commit,%llu,,%.9f,,,\n", (unsigned long long)token, committed);
        }
    });
}

static void recordRequest(id object, SEL selector, CFTimeInterval param, CFTimeInterval time) {
    NSNumber *serial = objc_getAssociatedObject(object, &serialKey);
    if (serial && activeHandler) {
        fprintf(events, "request,%llu,%llu,%.9f,%s,%.9f,%.9f\n", (unsigned long long)activeHandler,
                serial.unsignedLongLongValue, time, sel_getName(selector), param, activeHandlerStart);
    }
}

static void tracePresent(id object, SEL selector) {
    CFTimeInterval time = CACurrentMediaTime();
    present(object, selector);
    recordRequest(object, selector, 0, time);
}

static void traceTimedPresent(id object, SEL selector, CFTimeInterval param) {
    CFTimeInterval time = CACurrentMediaTime();
    if (selector == @selector(presentAtTime:)) {
        presentAtTime(object, selector, param);
    } else {
        presentAfterDuration(object, selector, param);
    }
    recordRequest(object, selector, param, time);
}

// Replace only the concrete class's method. Its implementation may be inherited.
static void replace(Class type, SEL selector, IMP replacement, IMP *original) {
    Method method = class_getInstanceMethod(type, selector);
    if (!method) return;
    *original = method_getImplementation(method);
    class_replaceMethod(type, selector, replacement, method_getTypeEncoding(method));
}

void traceDrawableStages(id<CAMetalDrawable> drawable, uint64_t serial) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSString *path = [NSString stringWithUTF8String:getenv("FORZA_DRAWABLE_TRACE")];
        path = [path stringByAppendingString:@".stages.csv"];
        int fd = open(path.fileSystemRepresentation, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0) return;
        events = fdopen(fd, "w");
        if (!events) { close(fd); return; }
        setvbuf(events, NULL, _IOLBF, 0);
        fputs("event,handler,serial,time,selector,parameter,handler_start\n", events);
        id<MTLCommandQueue> queue = [drawable.layer.device newCommandQueue];
        Class bufferClass = object_getClass([queue commandBuffer]);
        Class drawableClass = object_getClass(drawable);
        replace(bufferClass, @selector(commit), (IMP)traceCommit, (IMP *)&commitBuffer);
        replace(bufferClass, @selector(addScheduledHandler:), (IMP)traceScheduled, (IMP *)&addScheduled);
        replace(drawableClass, @selector(present), (IMP)tracePresent, (IMP *)&present);
        replace(drawableClass, @selector(presentAtTime:), (IMP)traceTimedPresent, (IMP *)&presentAtTime);
        replace(drawableClass, @selector(presentAfterMinimumDuration:), (IMP)traceTimedPresent, (IMP *)&presentAfterDuration);
    });
    if (events) objc_setAssociatedObject(drawable, &serialKey, @(serial), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}
