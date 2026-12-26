// In-process, one window only. The caller runs on a worker thread.
// No screen rectangle, file, clipboard or window activation is involved.
#import <Foundation/Foundation.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <CoreGraphics/CoreGraphics.h>

static CGImageRef copyWindow(CGWindowID number) API_AVAILABLE(macos(14.0)) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block id result = nil;
    [SCShareableContent getShareableContentExcludingDesktopWindows:YES
                              onScreenWindowsOnly:YES
                                completionHandler:^(SCShareableContent *content, NSError *error) {
        if (!error) {
            for (SCWindow *w in content.windows) {
                if (w.windowID != number || w.windowLayer != 0) continue;
                SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:w];
                if (!filter) break;
                double width = round(w.frame.size.width * filter.pointPixelScale);
                double height = round(w.frame.size.height * filter.pointPixelScale);
                if (!(width > 0 && height > 0 && width * height <= 40000000)) break;
                SCStreamConfiguration *config = [SCStreamConfiguration new];
                config.width = (size_t)width;
                config.height = (size_t)height;
                config.showsCursor = NO;
                config.ignoreShadowsSingleWindow = YES;
                if (@available(macOS 14.2, *)) config.includeChildWindows = NO;
                [SCScreenshotManager captureImageWithFilter:filter configuration:config
                    completionHandler:^(CGImageRef image, NSError *failure) {
                        if (image && !failure)
                            result = CFBridgingRelease(CGImageRetain(image));
                        dispatch_semaphore_signal(done);
                    }];
                return;
            }
        }
        dispatch_semaphore_signal(done);
    }];
    // Late completion owns its storage and never touches Python or the caller's buffer.
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC)))
        return NULL;
    return result ? CGImageRetain((__bridge CGImageRef)result) : NULL;
}

// Caller copies opaque, top-down little-endian RGB32 and releases it with window_free.
void *window_pixels(uint32_t number, int *width, int *height) {
    @autoreleasepool {
        if (!number || !width || !height || !CGPreflightScreenCaptureAccess()) return NULL;
        CGImageRef image = NULL;
        if (@available(macOS 14.0, *)) image = copyWindow(number);
        if (!image) return NULL;
        size_t w = CGImageGetWidth(image), h = CGImageGetHeight(image);
        void *pixels = NULL;
        if (w && h && w <= 40000000 / h) {
            pixels = calloc(w*h, 4);
            CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
            CGContextRef ctx = pixels && space ? CGBitmapContextCreate(pixels, w, h, 8, w*4,
                space, kCGBitmapByteOrder32Little | kCGImageAlphaPremultipliedFirst) : NULL;
            if (space) CGColorSpaceRelease(space);
            if (ctx) {
                CGRect bounds = CGRectMake(0, 0, w, h);
                CGContextSetRGBFillColor(ctx, 1, 1, 1, 1);
                CGContextFillRect(ctx, bounds);
                CGContextDrawImage(ctx, bounds, image);
                CGContextRelease(ctx);
                *width = (int)w;
                *height = (int)h;
            } else {
                free(pixels);
                pixels = NULL;
            }
        }
        CGImageRelease(image);
        return pixels;
    }
}

void window_free(void *pixels) { free(pixels); }
