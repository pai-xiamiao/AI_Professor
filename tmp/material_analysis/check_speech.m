#import <Foundation/Foundation.h>
#import <Speech/Speech.h>

int main(void) {
    @autoreleasepool {
        SFSpeechRecognizerAuthorizationStatus status = [SFSpeechRecognizer authorizationStatus];
        NSLocale *locale = [[NSLocale alloc] initWithLocaleIdentifier:@"zh-CN"];
        SFSpeechRecognizer *recognizer = [[SFSpeechRecognizer alloc] initWithLocale:locale];
        printf("authorization=%ld\n", (long)status);
        printf("available=%s\n", recognizer.available ? "true" : "false");
        printf("on_device=%s\n", recognizer.supportsOnDeviceRecognition ? "true" : "false");
    }
    return 0;
}
