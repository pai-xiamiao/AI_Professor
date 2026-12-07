#import <AVFoundation/AVFoundation.h>
#import <CoreMedia/CoreMedia.h>
#include <stdint.h>
#include <stdio.h>

static void write_u16(FILE *file, uint16_t value) {
    fwrite(&value, sizeof(value), 1, file);
}

static void write_u32(FILE *file, uint32_t value) {
    fwrite(&value, sizeof(value), 1, file);
}

static void write_wav_header(FILE *file, uint32_t data_size, uint32_t sample_rate) {
    const uint16_t channels = 1;
    const uint16_t bits_per_sample = 16;
    const uint32_t byte_rate = sample_rate * channels * bits_per_sample / 8;
    const uint16_t block_align = channels * bits_per_sample / 8;

    fwrite("RIFF", 1, 4, file);
    write_u32(file, 36 + data_size);
    fwrite("WAVE", 1, 4, file);
    fwrite("fmt ", 1, 4, file);
    write_u32(file, 16);
    write_u16(file, 1);
    write_u16(file, channels);
    write_u32(file, sample_rate);
    write_u32(file, byte_rate);
    write_u16(file, block_align);
    write_u16(file, bits_per_sample);
    fwrite("data", 1, 4, file);
    write_u32(file, data_size);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 3 || argc > 4) {
            fprintf(stderr, "usage: extract_audio input output [duration_seconds]\n");
            return 2;
        }

        NSString *input_path = [NSString stringWithUTF8String:argv[1]];
        NSString *output_path = [NSString stringWithUTF8String:argv[2]];
        AVURLAsset *asset = [AVURLAsset URLAssetWithURL:[NSURL fileURLWithPath:input_path] options:nil];
        NSArray<AVAssetTrack *> *tracks = [asset tracksWithMediaType:AVMediaTypeAudio];
        AVAssetTrack *track = tracks.firstObject;
        if (!track) {
            fprintf(stderr, "no audio track\n");
            return 3;
        }

        const AudioStreamBasicDescription *source_format = NULL;
        NSArray *format_descriptions = track.formatDescriptions;
        if (format_descriptions.count > 0) {
            source_format = CMAudioFormatDescriptionGetStreamBasicDescription(
                (__bridge CMAudioFormatDescriptionRef)format_descriptions.firstObject
            );
        }
        const uint32_t sample_rate = source_format ? (uint32_t)source_format->mSampleRate : 32000;
        const uint32_t channels = source_format ? source_format->mChannelsPerFrame : 1;
        if (channels != 1) {
            fprintf(stderr, "only mono input is supported (source has %u channels)\n", channels);
            return 10;
        }

        NSError *error = nil;
        AVAssetReader *reader = [[AVAssetReader alloc] initWithAsset:asset error:&error];
        if (!reader) {
            fprintf(stderr, "reader error: %s\n", error.localizedDescription.UTF8String);
            return 4;
        }

        NSDictionary *settings = @{
            AVFormatIDKey: @(kAudioFormatLinearPCM),
            AVLinearPCMBitDepthKey: @16,
            AVLinearPCMIsBigEndianKey: @NO,
            AVLinearPCMIsFloatKey: @NO,
            AVLinearPCMIsNonInterleaved: @NO,
        };
        AVAssetReaderTrackOutput *track_output = [[AVAssetReaderTrackOutput alloc] initWithTrack:track outputSettings:settings];
        track_output.alwaysCopiesSampleData = NO;
        if (![reader canAddOutput:track_output]) {
            fprintf(stderr, "cannot add reader output\n");
            return 5;
        }
        [reader addOutput:track_output];
        if (argc == 4) {
            const double duration_seconds = atof(argv[3]);
            if (duration_seconds <= 0) {
                fprintf(stderr, "duration_seconds must be positive\n");
                return 11;
            }
            reader.timeRange = CMTimeRangeMake(kCMTimeZero, CMTimeMakeWithSeconds(duration_seconds, 600));
        }

        FILE *output = fopen(output_path.fileSystemRepresentation, "wb+");
        if (!output) {
            perror("fopen");
            return 6;
        }
        write_wav_header(output, 0, sample_rate);

        if (![reader startReading]) {
            fprintf(stderr, "start error: %s code=%ld info=%s\n",
                    reader.error.domain.UTF8String,
                    (long)reader.error.code,
                    reader.error.userInfo.description.UTF8String);
            fclose(output);
            return 7;
        }

        uint64_t total = 0;
        while (reader.status == AVAssetReaderStatusReading) {
            CMSampleBufferRef sample = [track_output copyNextSampleBuffer];
            if (!sample) {
                break;
            }
            CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
            if (block) {
                size_t length = CMBlockBufferGetDataLength(block);
                char *buffer = malloc(length);
                if (!buffer) {
                    CFRelease(sample);
                    fclose(output);
                    return 8;
                }
                CMBlockBufferCopyDataBytes(block, 0, length, buffer);
                fwrite(buffer, 1, length, output);
                total += length;
                free(buffer);
            }
            CFRelease(sample);
        }

        if (reader.status == AVAssetReaderStatusFailed) {
            fprintf(stderr, "read error: %s code=%ld info=%s\n",
                    reader.error.domain.UTF8String,
                    (long)reader.error.code,
                    reader.error.userInfo.description.UTF8String);
            fclose(output);
            return 9;
        }

        fseek(output, 0, SEEK_SET);
        write_wav_header(output, (uint32_t)total, sample_rate);
        fclose(output);
        printf("wrote %llu bytes\n", total);
    }
    return 0;
}
