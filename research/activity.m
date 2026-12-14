// Private to the disposable host test. No system settings or priorities are changed.
#import <Foundation/Foundation.h>
#import <sys/resource.h>
#import <sys/qos.h>

static id token;

int activity_start(void) {
    @autoreleasepool {
        if (token != nil) return 0;
        token = [NSProcessInfo.processInfo
            beginActivityWithOptions:NSActivityUserInitiatedAllowingIdleSystemSleep
                              reason:@"Checking Reflow desktop responsiveness"];
        return token != nil;
    }
}

void activity_end(void) {
    @autoreleasepool {
        if (token != nil) [NSProcessInfo.processInfo endActivity:token];
        token = nil;
    }
}

int current_qos(void) { return qos_class_self(); }
int background_policy(void) { return getpriority(PRIO_DARWIN_PROCESS, 0); }
