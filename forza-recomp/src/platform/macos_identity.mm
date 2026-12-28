#import <AppKit/AppKit.h>
#import <mach-o/getsect.h>
#import <mach-o/ldsyms.h>

#include <rex/ui/window.h>

namespace forza {
void ApplyMacGameIdentity(rex::ui::Window& window) {
  NSString* name = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleDisplayName"];
  if (!name.length) return;
  NSProcessInfo.processInfo.processName = name;
  window.SetTitle(name.UTF8String);

  // The launcher runs the bare executable, so the Dock icon must travel with it.
  unsigned long length = 0;
  const uint8_t* bytes = getsectiondata(&_mh_execute_header, "__TEXT", "__fh1_icon", &length);
  if (!bytes || !length) return;
  NSImage* icon = [[NSImage alloc] initWithData:[NSData dataWithBytes:bytes length:length]];
  if (!icon) return;
  NSApp.applicationIconImage = icon;
  for (NSWindow* native in NSApp.windows) {
    if ([native.title isEqualToString:name]) native.miniwindowImage = icon;
  }
}
}  // namespace forza
