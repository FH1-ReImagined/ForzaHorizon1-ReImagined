// Query the screen or mapped graphics libraries for the given game process.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#include <libproc.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static int mappedGraphicsLibraries(pid_t pid) {
    uint64_t address = 0;
    struct proc_regionwithpathinfo info;
    while (proc_pidinfo(pid, PROC_PIDREGIONPATHINFO, address, &info, sizeof(info)) == sizeof(info)) {
        const char *path = info.prp_vip.vip_path;
        const char *name = strrchr(path, '/');
        if (name && (!strcmp(name, "/librexruntime.dylib") ||
                     !strcmp(name, "/librexgpu-xenos.dylib") || !strcmp(name, "/libMoltenVK.dylib")))
            puts(path);
        const uint64_t end = info.prp_prinfo.pri_address + info.prp_prinfo.pri_size;
        if (end <= address) return 1;
        address = end;
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--images") && atoi(argv[2]) > 0)
        return mappedGraphicsLibraries((pid_t)atoi(argv[2]));
    if (argc != 2 || atoi(argv[1]) <= 0) return 2;
    @autoreleasepool {
        const pid_t pid = (pid_t)atoi(argv[1]);
        NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
            kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
        CGRect gameWindow = CGRectZero;
        double largest = 0;
        for (NSDictionary *window in windows) {
            if ([window[(__bridge NSString *)kCGWindowOwnerPID] intValue] != pid ||
                [window[(__bridge NSString *)kCGWindowLayer] intValue] != 0) continue;
            CGRect bounds;
            if (!CGRectMakeWithDictionaryRepresentation(
                    (__bridge CFDictionaryRef)window[(__bridge NSString *)kCGWindowBounds], &bounds)) continue;
            double area = bounds.size.width * bounds.size.height;
            if (area > largest) {
                largest = area;
                gameWindow = bounds;
            }
        }
        NSDictionary *result = @{@"available": @NO};
        double maximumArea = 0;
        for (NSScreen *screen in NSScreen.screens) {
            CGDirectDisplayID display = [screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue];
            CGRect overlap = CGRectIntersection(gameWindow, CGDisplayBounds(display));
            if (CGRectIsEmpty(overlap)) continue;
            double area = overlap.size.width * overlap.size.height;
            if (area <= maximumArea) continue;
            maximumArea = area;
            result = @{@"available": @YES, @"built_in": @(!!CGDisplayIsBuiltin(display) ? YES : NO),
                       @"display_id": @(display), @"name": screen.localizedName,
                       @"maximum_fps": @(screen.maximumFramesPerSecond),
                       @"backing_scale": @(screen.backingScaleFactor), @"window_fraction": @(area / largest)};
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
        return json && fwrite(json.bytes, 1, json.length, stdout) == json.length ? 0 : 1;
    }
}
