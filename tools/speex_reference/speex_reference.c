/*
 * Orb for Pebble: makes the streams that the tests of Orb's Speex decoder compare it with. Not part
 * of Orb, and no build of Orb compiles it. speex_reference.py beside it does, together with the
 * sources of libspeex, and says how to run it.
 *
 *   speex_reference streams RECORDING OUT SEED ROUNDS   make streams, decode them, write both
 *   speex_reference speed RECORDING ROUNDS              time the decoder on the recording
 *   speex_reference samples STREAMS NAME                decode one stream again, write its samples
 *                                                       to the standard output
 *
 * RECORDING is a sequence of frames, each one length byte followed by that many bytes.
 * OUT is a sequence of streams:
 *   1 byte    length of the name
 *             the name
 *   2 bytes   number of frames, the lower byte first
 *   for each frame
 *     1 byte  length of the frame, 1 to 255
 *             the frame
 *     1 byte  the result: 0 decoded, 255 end of stream, 254 corrupt
 *     4 bytes only for a decoded frame: the CRC-32 of its 640 bytes of samples, the lowest byte first
 *
 * The decoder is called as Orb called it when it still used libspeex: wideband, 16 kHz, no other
 * settings, and one decoder for one stream.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include <speex/speex.h>
#include <speex/speex_callbacks.h>

#define FRAME_SAMPLES 320
#define MAX_FRAMES 400
#define NARROWBAND_MODES 9
#define HIGH_BAND_MODES 5

typedef struct {
    char name[256];
    int count;
    unsigned char size[MAX_FRAMES];
    unsigned char bytes[MAX_FRAMES][256];
} Stream;

/* Bits of the parameters of each mode, without the bits that name the mode. */
static const int narrowband_bits[NARROWBAND_MODES] = {0, 38, 114, 155, 215, 295, 359, 487, 74};
static const int high_band_bits[HIGH_BAND_MODES] = {0, 32, 108, 188, 348};

static unsigned char recording[1 << 16];
static long recording_size, recording_at;
static unsigned long long random_state;
static FILE *out;

static unsigned next_random(void)
{
    random_state ^= random_state << 13;
    random_state ^= random_state >> 7;
    random_state ^= random_state << 17;
    return (unsigned)(random_state >> 11);
}

static void seed_random(unsigned long long seed)
{
    random_state = seed * 0x9E3779B97F4A7C15ull + 1;
}

static unsigned crc32(const unsigned char *data, int size)
{
    unsigned crc = ~0u;
    for (int i = 0; i < size; i++) {
        crc ^= data[i];
        for (int j = 0; j < 8; j++)
            crc = (crc >> 1) ^ (0xEDB88320u & -(crc & 1));
    }
    return ~crc;
}

typedef struct {
    SpeexBits bits;
    void *state;
} Decoder;

static void open_decoder(Decoder *decoder)
{
    spx_int32_t rate = 16000;
    speex_bits_init(&decoder->bits);
    decoder->state = speex_decoder_init(&speex_wb_mode);
    speex_decoder_ctl(decoder->state, SPEEX_SET_SAMPLING_RATE, &rate);
}

static int decode(Decoder *decoder, unsigned char *frame, int size, unsigned char *pcm)
{
    spx_int16_t samples[FRAME_SAMPLES] = {0};
    speex_bits_read_from(&decoder->bits, (char *)frame, size);
    int result = speex_decode_int(decoder->state, &decoder->bits, samples);
    for (int i = 0; i < FRAME_SAMPLES; i++) {
        pcm[2 * i] = samples[i] & 0xff;
        pcm[2 * i + 1] = (samples[i] >> 8) & 0xff;
    }
    return result;
}

static void close_decoder(Decoder *decoder)
{
    speex_decoder_destroy(decoder->state);
    speex_bits_destroy(&decoder->bits);
}

static void write_stream(Stream *stream)
{
    Decoder decoder;
    open_decoder(&decoder);
    fputc((int)strlen(stream->name), out);
    fputs(stream->name, out);
    fputc(stream->count & 0xff, out);
    fputc(stream->count >> 8, out);
    for (int i = 0; i < stream->count; i++) {
        unsigned char pcm[2 * FRAME_SAMPLES];
        int result = decode(&decoder, stream->bytes[i], stream->size[i], pcm);
        fputc(stream->size[i], out);
        fwrite(stream->bytes[i], 1, stream->size[i], out);
        fputc(result & 0xff, out);
        if (result == 0) {
            unsigned crc = crc32(pcm, sizeof pcm);
            for (int j = 0; j < 4; j++)
                fputc((crc >> (8 * j)) & 0xff, out);
        }
    }
    close_decoder(&decoder);
    stream->count = 0;
}

static void add_bits(Stream *stream, SpeexBits *bits)
{
    char buffer[2000];
    int size = speex_bits_write(bits, buffer, sizeof buffer);
    if (size < 1)
        size = 1;
    if (size > 255)
        size = 255;
    memcpy(stream->bytes[stream->count], buffer, size);
    stream->size[stream->count++] = size;
}

/* ------------------------------------------------------------ frames an encoder makes of a sound */

enum { VOICE, LOUD_NOISE, PULSES, FADING, SOUNDS };

/* One frame of a made-up sound. `time` counts its samples from the start of the stream. */
static void make_sound(int sound, long time, double *filter, spx_int16_t *samples)
{
    for (int i = 0; i < FRAME_SAMPLES; i++, time++) {
        double t = time / 16000.0, value = 0, noise = (int)(next_random() % 65536) - 32768;
        switch (sound) {
        case VOICE: {
            /* A pitch that glides, through two resonances, with breaks of noise. */
            double pitch = 110 + 60 * sin(2 * M_PI * 0.7 * t), period = 16000 / pitch;
            double input = fmod(time, period) < 1 ? 9000 : noise * 0.01;
            if (fmod(t, 0.5) > 0.4)
                input = noise * 0.06;
            for (int f = 0; f < 2; f++) {
                double frequency = f ? 1500 + 700 * sin(2 * M_PI * 1.3 * t) : 500 + 250 * sin(2 * M_PI * 1.9 * t);
                double radius = f ? 0.95 : 0.97, *memory = filter + 2 * f;
                double output = input + 2 * radius * cos(2 * M_PI * frequency / 16000) * memory[0]
                                - radius * radius * memory[1];
                memory[1] = memory[0];
                memory[0] = output;
                input = f ? output : output * 0.4;
            }
            value = input;
            break;
        }
        case LOUD_NOISE:
            value = noise * 1.5;
            break;
        case PULSES:
            /* Full scale, with a period that doubles its rate each half second. */
            value = (time / (200 >> (time / 8000 % 4))) % 2 ? 32767 : -32768;
            break;
        case FADING:
            value = 28000 * exp(-t * 12) * sin(2 * M_PI * (300 + 3000 * t) * t) + noise * 0.0005;
            break;
        }
        samples[i] = value > 32767 ? 32767 : value < -32768 ? -32768 : (spx_int16_t)value;
    }
}

static void encode(Stream *stream, int sound, int low, int high, int variable, int frames)
{
    SpeexBits bits;
    void *encoder = speex_encoder_init(&speex_wb_mode);
    double filter[4] = {0};
    spx_int32_t on = 1, complexity = 1 + next_random() % 4;
    speex_encoder_ctl(encoder, SPEEX_SET_COMPLEXITY, &complexity);
    if (variable) {
        float quality = 2 + next_random() % 8;
        speex_encoder_ctl(encoder, SPEEX_SET_VBR, &on);
        speex_encoder_ctl(encoder, SPEEX_SET_VAD, &on);
        speex_encoder_ctl(encoder, SPEEX_SET_DTX, &on);
        speex_encoder_ctl(encoder, SPEEX_SET_VBR_QUALITY, &quality);
    } else {
        spx_int32_t low_mode = low, high_mode = high;
        speex_encoder_ctl(encoder, SPEEX_SET_LOW_MODE, &low_mode);
        speex_encoder_ctl(encoder, SPEEX_SET_HIGH_MODE, &high_mode);
    }
    speex_bits_init(&bits);
    for (int i = 0; i < frames; i++) {
        spx_int16_t samples[FRAME_SAMPLES];
        make_sound(variable && i % 100 < 50 ? VOICE : sound, (long)i * FRAME_SAMPLES, filter, samples);
        if (variable && i % 100 >= 50)
            for (int j = 0; j < FRAME_SAMPLES; j++)
                samples[j] = next_random() % 9;
        speex_bits_reset(&bits);
        speex_encode_int(encoder, samples, &bits);
        add_bits(stream, &bits);
    }
    speex_bits_destroy(&bits);
    speex_encoder_destroy(encoder);
}

/* ------------------------------------------------------------------- frames with random parameters */

static void pack_random(SpeexBits *bits, int count)
{
    while (count-- > 0)
        speex_bits_pack(bits, next_random() & 1, 1);
}

static void pack_high_band(SpeexBits *bits, int mode)
{
    speex_bits_pack(bits, 1, 1);
    speex_bits_pack(bits, mode, 3);
    pack_random(bits, mode < HIGH_BAND_MODES ? high_band_bits[mode] : 0);
}

static void pack_frame(SpeexBits *bits, int low, int high)
{
    speex_bits_pack(bits, 0, 1);
    speex_bits_pack(bits, low, 4);
    pack_random(bits, low < NARROWBAND_MODES ? narrowband_bits[low] : 0);
    /* Without a high band the frame ends here, or the mode that sends nothing is named. */
    if (high || next_random() % 2)
        pack_high_band(bits, high);
}

static void random_frames(Stream *stream, int low, int high, int frames)
{
    SpeexBits bits;
    speex_bits_init(&bits);
    for (int i = 0; i < frames; i++) {
        /* One random number in a statement, so that every compiler makes the same streams. */
        int high_mode = high < 0 ? (int)(next_random() % HIGH_BAND_MODES) : high;
        int low_mode = low < 0 ? (int)(next_random() % NARROWBAND_MODES) : low;
        speex_bits_reset(&bits);
        pack_frame(&bits, low_mode, high_mode);
        add_bits(stream, &bits);
    }
    speex_bits_destroy(&bits);
}

/*
 * Pauses: a frame with a high band, then frames in which the encoder says that it sends nothing. For
 * those the decoder makes noise in the high band, at the level of the last frame that had one.
 */
static void pauses(Stream *stream, int frames)
{
    SpeexBits bits;
    speex_bits_init(&bits);
    for (int i = 0; i < frames; i++) {
        speex_bits_reset(&bits);
        if (i % 4 == 0) {
            pack_frame(&bits, 1 + i / 4 % (NARROWBAND_MODES - 1), 1 + i / 4 % (HIGH_BAND_MODES - 1));
        } else {
            speex_bits_pack(&bits, 1, 5);
            pack_random(&bits, narrowband_bits[1] - 4);
            speex_bits_pack(&bits, 15, 4);
        }
        add_bits(stream, &bits);
    }
    speex_bits_destroy(&bits);
}

/* Frames with messages, more than one layer for the high band, unused modes and early ends. */
static void unusual_frames(Stream *stream, int frames)
{
    static const int message_bits[16] = {1, 1, 4, 4, 4, 4, 4, 4, 8, 8, 16, 16, 32, 32, 64, 64};
    SpeexBits bits;
    speex_bits_init(&bits);
    for (int i = 0; i < frames; i++) {
        speex_bits_reset(&bits);
        for (int parts = next_random() % 4; parts > 0; parts--) {
            int kind = next_random() % 16;
            switch (next_random() % 4) {
            case 0:
                pack_high_band(&bits, next_random() % 4 ? 1 + next_random() % 2 : next_random() % 8);
                break;
            case 1: {
                int size = next_random() % 8;
                speex_bits_pack(&bits, 13, 5);
                speex_bits_pack(&bits, size, 4);
                pack_random(&bits, 5 + 8 * size);
                break;
            }
            default:
                speex_bits_pack(&bits, 14, 5);
                speex_bits_pack(&bits, kind, 4);
                pack_random(&bits, message_bits[kind]);
            }
        }
        int high = next_random() % 8;
        unsigned low = next_random();
        low %= next_random() % 4 ? NARROWBAND_MODES : 16;
        pack_frame(&bits, low, high);
        add_bits(stream, &bits);
    }
    speex_bits_destroy(&bits);
}

/* ------------------------------------------------------------------------------- damaged frames */

/* Bit flips, random bytes, cut and stretched frames, all made from the recording. */
static void damaged_frames(Stream *stream, int frames)
{
    for (int i = 0; i < frames; i++) {
        unsigned char *frame = stream->bytes[stream->count];
        unsigned kind = next_random() % 8;
        if (recording_at >= recording_size)
            recording_at = 0;
        int size = recording[recording_at++];
        memcpy(frame, recording + recording_at, size);
        recording_at += size;
        if (kind < 4) {
            for (int flips = 1 + next_random() % 6; flips; flips--)
                frame[next_random() % size] ^= 1u << (next_random() % 8);
        } else if (kind == 4) {
            for (int j = 0; j < size; j++)
                if (next_random() % 4 == 0)
                    frame[j] = next_random();
        } else if (kind == 5) {
            int kept = size;
            size = 1 + next_random() % 255;
            for (int j = 0; j < size; j++)
                if (j >= kept || next_random() % 3 == 0)
                    frame[j] = next_random();
        } else if (kind == 6) {
            size = 1 + next_random() % size;
        }
        stream->size[stream->count++] = size;
    }
}

static void noise_frames(Stream *stream, int frames)
{
    for (int i = 0; i < frames; i++) {
        int size = 1 + next_random() % 255;
        for (int j = 0; j < size; j++)
            stream->bytes[stream->count][j] = next_random();
        stream->size[stream->count++] = size;
    }
}

static void make_streams(unsigned long long seed, long rounds)
{
    static Stream stream;
    for (long round = 0; round < rounds; round++) {
        seed_random(seed + round);
        recording_at = 0;
        for (int skip = next_random() % 300; skip; skip--)
            recording_at += 1 + recording[recording_at];
#define NAME(...) sprintf(stream.name, __VA_ARGS__)
        for (int low = 0; low < NARROWBAND_MODES; low++)
            for (int high = 0; high < HIGH_BAND_MODES; high++) {
                /* Each pair of modes gets another sound with each round. */
                int sound = (low + high + round) % SOUNDS;
                encode(&stream, sound, low, high, 0, 30);
                NAME("%llu encoded low %d high %d sound %d", seed + round, low, high, sound);
                write_stream(&stream);
                random_frames(&stream, low, high, 12);
                NAME("%llu random low %d high %d", seed + round, low, high);
                write_stream(&stream);
            }
        encode(&stream, LOUD_NOISE, 0, 0, 1, 200);
        NAME("%llu encoded with a variable rate and pauses", seed + round);
        write_stream(&stream);
        random_frames(&stream, -1, -1, 200);
        NAME("%llu random modes", seed + round);
        write_stream(&stream);
        unusual_frames(&stream, 300);
        NAME("%llu unusual frames", seed + round);
        write_stream(&stream);
        for (int part = 0; part < 8; part++) {
            damaged_frames(&stream, 60);
            NAME("%llu damaged %d", seed + round, part);
            write_stream(&stream);
        }
        for (int part = 0; part < 4; part++) {
            noise_frames(&stream, 60);
            NAME("%llu noise %d", seed + round, part);
            write_stream(&stream);
        }
        pauses(&stream, 32);
        NAME("%llu pauses", seed + round);
        write_stream(&stream);
    }
}

static void time_decoder(long rounds)
{
    unsigned char pcm[2 * FRAME_SAMPLES];
    long frames = 0;
    struct timespec from, to;
    clock_gettime(CLOCK_MONOTONIC, &from);
    for (long round = 0; round < rounds; round++) {
        Decoder decoder;
        open_decoder(&decoder);
        for (long at = 0; at < recording_size; at += 1 + recording[at], frames++)
            decode(&decoder, recording + at + 1, recording[at], pcm);
        close_decoder(&decoder);
    }
    clock_gettime(CLOCK_MONOTONIC, &to);
    double seconds = (to.tv_sec - from.tv_sec) + (to.tv_nsec - from.tv_nsec) / 1e9;
    printf("%ld frames, %.2f microseconds a frame, %.0f times real time\n", frames, seconds * 1e6 / frames,
           frames * 0.02 / seconds);
}

static int write_samples(const char *path, const char *name)
{
    FILE *in = fopen(path, "rb");
    int length;
    if (!in)
        return 2;
    while ((length = fgetc(in)) != EOF) {
        char found[256] = {0};
        if (fread(found, 1, length, in) != (size_t)length)
            return 2;
        int wanted = !strcmp(found, name), count = fgetc(in);
        count |= fgetc(in) << 8;
        Decoder decoder;
        open_decoder(&decoder);
        while (count--) {
            unsigned char frame[256], pcm[2 * FRAME_SAMPLES];
            int size = fgetc(in);
            if (fread(frame, 1, size, in) != (size_t)size)
                return 2;
            if (decode(&decoder, frame, size, pcm) == 0 && wanted)
                fwrite(pcm, 1, sizeof pcm, stdout);
            if (fgetc(in) == 0)
                fseek(in, 4, SEEK_CUR);
        }
        close_decoder(&decoder);
        if (wanted)
            return 0;
    }
    return 1;
}

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "samples"))
        return write_samples(argv[2], argv[3]);
    FILE *in = argc >= 4 ? fopen(argv[2], "rb") : NULL;
    if (!in)
        return 2;
    recording_size = fread(recording, 1, sizeof recording, in);
    fclose(in);
    if (argc == 4 && !strcmp(argv[1], "speed")) {
        time_decoder(atol(argv[3]));
        return 0;
    }
    if (argc != 6 || strcmp(argv[1], "streams") || !(out = fopen(argv[3], "wb")))
        return 2;
    make_streams(strtoull(argv[4], NULL, 10), atol(argv[5]));
    return fclose(out) ? 1 : 0;
}
