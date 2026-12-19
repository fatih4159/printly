// Linux usbfs, Brother DCP-7030. Protocol reference: github.com/tm4n/dcp7030
#include <linux/usbdevice_fs.h>
#include <sys/ioctl.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fail(const char *step) {
    int code = errno;
    fprintf(stderr, "%s (errno %d: %s)", step, code, strerror(code));
    return 1;
}

// Select only the interface containing both Brother bulk endpoints.
static int scanner_interface(int fd, struct usbdevfs_setinterface *alt) {
    unsigned char data[65536];
    int size = read(fd, data, sizeof data);
    if (size < 0) return fail("USB-Deskriptoren lesen");
    int mask = 0, active = 0;
    for (int i=0; i+2 <= size && data[i]>=2 && i+data[i]<=size; i+=data[i]) {
        unsigned char *d = data+i;
        if (d[1]==4 && d[0]>=9) {
            alt->interface = d[2];
            alt->altsetting = d[3];
            mask = 0;
            active = d[5] != 7;
        } else if (active && d[1]==5 && d[0]>=7 && (d[3]&3)==2) {
            if (d[2]==0x83) mask |= 1;
            if (d[2]==4) mask |= 2;
            if (mask==3) return 0;
        }
    }
    fprintf(stderr, "Scanner-Endpunkte 83/04 fehlen (%d Deskriptorbytes)", size);
    return 1;
}

static int control(int fd, unsigned char op) {
    unsigned char reply[5];
    struct usbdevfs_ctrltransfer cmd = {0xc0, op, 2, 0, 5, 2000, reply};
    int n = ioctl(fd, USBDEVFS_CONTROL, &cmd);
    if (n < 0) return fail("USB-Steuertransfer");
    return 0;
}

static int64_t now_ms(void) {
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) { perror("clock_gettime"); exit(1); }
    return (int64_t)time.tv_sec * 1000 + time.tv_nsec / 1000000;
}

static int capture(int fd) {
    // 300 dpi grayscale, printable width and A4 length.
    char setup[] = "\033X\nR=300,300\nM=GRAY64\nC=NONE\nB=50\nN=50\nU=OFF\nP=OFF\nA=0,0,2448,3508\n\200";
    struct usbdevfs_bulktransfer tx = {4, sizeof setup - 1, 3000, setup};
    int sent = ioctl(fd, USBDEVFS_BULK, &tx);
    if (sent < 0) return fail("Scanbefehl senden");
    if (sent != (int)tx.len) { fprintf(stderr, "Scanbefehl unvollständig"); return 1; }
    unsigned char packet[12288];
    struct usbdevfs_bulktransfer rx = {0x83, sizeof packet, 1500, packet};
    int remaining = 10000000;
    // Empty USB packets may arrive immediately while the lamp warms up.
    int empty = 0, timeouts = 0;
    int64_t start = now_ms(), last = start;
    for (;;) {
        int64_t now = now_ms();
        int received = 10000000 - remaining;
        int64_t wait = (received ? 15000 : 45000) - (now - last);
        int64_t budget = 70000 - (now - start);
        if (wait > budget) wait = budget;
        if (wait <= 0) {
            fprintf(stderr, "%s nach %lld s, %d Bildbytes, %d Leerpakete, %d USB-Timeouts",
                    budget <= 0 ? "Gesamtzeit erreicht" : received ? "Datenfluss unterbrochen" : "Keine Bilddaten",
                    (long long)((now - start)/1000), received, empty, timeouts);
            return 1;
        }
        rx.timeout = wait < 1500 ? (unsigned)wait : 1500;
        int n = ioctl(fd, USBDEVFS_BULK, &rx);
        if (!n || (n < 0 && errno == ETIMEDOUT)) {
            if (!n) {
                empty++;
                usleep(50000);
            } else {
                timeouts++;
            }
            continue;
        }
        if (n == 1 && packet[0] == 0x80) return fflush(stdout) != 0;
        if (n < 0) return fail("Bild lesen");
        if (n <= 2) { fprintf(stderr, "Scannerstatus 0x%02x nach %d Bytes", packet[0], 10000000-remaining); return 1; }
        if (n > remaining) { fprintf(stderr, "Bild über 10 MB"); return 1; }
        last = now_ms();
        remaining -= n;
        if (fwrite(packet, 1, n, stdout) != (size_t)n) return 1;
    }

}

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    alarm(80);
    int fd = open(argv[1], O_RDWR | O_NOFOLLOW);
    unsigned char desc[18];
    unsigned int iface = 0;
    struct usbdevfs_setinterface alt = {0, 0};
    if (fd < 0) return fail("USB-Gerät öffnen");
    if (read(fd, desc, 18) != 18 || memcmp(desc + 8, "\xf9\x04\xea\x01", 4)) {
        fprintf(stderr, "USB-Kennung geändert. Scanner erneut auswählen.");
        return 1;
    }
    if (scanner_interface(fd, &alt)) return 1;
    iface = alt.interface;
    if (ioctl(fd, USBDEVFS_CLAIMINTERFACE, &iface)) return fail("Scanner belegen");
    int result = 1;
    // A single alternate setting may reject SET_INTERFACE on older devices.
    if (ioctl(fd, USBDEVFS_SETINTERFACE, &alt) && (alt.altsetting || errno != EPIPE)) {
        fail("USB-Schnittstelle aktivieren");
    } else if (!control(fd, 1)) {
        result = capture(fd);
        control(fd, 2);
    }
    ioctl(fd, USBDEVFS_RELEASEINTERFACE, &iface);
    close(fd);
    return result;
}
