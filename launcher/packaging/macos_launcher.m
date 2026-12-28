// Keep the source launcher's Python/Qt process inside its own native app bundle.
#import <AppKit/AppKit.h>
#include <dlfcn.h>
#include <unistd.h>

static int startupError(NSString *detail) {
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"Forza Horizon 1: ReImagined Launcher could not start";
    alert.informativeText = detail;
    [alert runModal];
    return 1;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        NSDictionary *info = NSBundle.mainBundle.infoDictionary;
        NSString *python = info[@"FH1PythonExecutable"];
        NSString *script = info[@"FH1LauncherScript"];
        if (![NSFileManager.defaultManager isExecutableFileAtPath:python] ||
            ![NSFileManager.defaultManager fileExistsAtPath:script]) {
            return startupError(@"Open this checkout and run the launcher setup again to reconnect its Python environment.");
        }
        char **args = calloc((size_t)argc + 2, sizeof(*args));
        if (!args) return 1;
        args[0] = (char *)python.fileSystemRepresentation;
        args[1] = (char *)script.fileSystemRepresentation;
        for (int i = 1; i < argc; ++i) args[i + 1] = argv[i];
        NSString *libraryPath = info[@"FH1PythonLibrary"];
        if (![NSFileManager.defaultManager fileExistsAtPath:libraryPath]) {
            // Homebrew can remove the previous framework during a patch upgrade while
            // the venv's executable still works. Its normal source entry refreshes this bundle.
            execv(args[0], args);
        }
        void *library = dlopen(libraryPath.fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL);
        int (*pythonMain)(int, char **) = library ? dlsym(library, "Py_BytesMain") : NULL;
        if (!pythonMain) {
            return startupError(@"The launcher's Python installation is unavailable. Run the launcher setup again.");
        }
        // The venv must own sys.prefix and sys.executable. Build helpers and driver probes
        // invoke sys.executable as a normal Python interpreter.
        setenv("__PYVENV_LAUNCHER__", python.fileSystemRepresentation, 1);
        setenv("FH1_NATIVE_LAUNCHER_STARTED", "1", 1);
        int status = pythonMain(argc + 1, args);
        free(args);
        return status;
    }
}
