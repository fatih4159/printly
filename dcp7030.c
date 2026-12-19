// Linux usbfs, Brother DCP-7030. Protocol reference: github.com/tm4n/dcp7030
#include <linux/usbdevice_fs.h>
#include <sys/ioctl.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int control(int fd, unsigned char op) {
    unsigned char reply[5];
    struct usbdevfs_ctrltransfer cmd = {0xc0, op, 2, 0, 5, 2000, reply};
    return ioctl(fd, USBDEVFS_CONTROL, &cmd) == 5;
}

static int capture(int fd) {
    // 300 dpi grayscale, printable width and A4 length.
    char setup[] = "\033X\nR=300,300\nM=GRAY64\nC=NONE\nB=50\nN=50\nU=OFF\nP=OFF\nA=0,0,2448,3508\n\200";
    struct usbdevfs_bulktransfer tx = {4, sizeof setup - 1, 3000, setup};
    if (ioctl(fd, USBDEVFS_BULK, &tx) != (int)tx.len) return 1;
    unsigned char packet[12288];
    struct usbdevfs_bulktransfer rx = {0x83, sizeof packet, 1500, packet};
    int remaining = 10000000;
    for (int idle = 0; idle < 12;) {
        int n = ioctl(fd, USBDEVFS_BULK, &rx);
        if (!n || (n < 0 && errno == ETIMEDOUT)) {
            idle++;
            if (!n) usleep(200000);
            continue;
        }
        if (n == 1 && packet[0] == 0x80) return fflush(stdout) != 0;
        if (n <= 2 || n > remaining) return 1;
        idle = 0;
        remaining -= n;
        if (fwrite(packet, 1, n, stdout) != (size_t)n) return 1;
    }
    return 1;
}

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    alarm(80);
    int fd = open(argv[1], O_RDWR | O_NOFOLLOW);
    unsigned char desc[18];
    unsigned int iface = 0;
    struct usbdevfs_setinterface alt = {0, 0};
    if (fd < 0 || read(fd, desc, 18) != 18 ||
        memcmp(desc + 8, "\xf9\x04\xea\x01", 4) ||
        ioctl(fd, USBDEVFS_CLAIMINTERFACE, &iface)) return 1;
    int result = 1;
    if (!ioctl(fd, USBDEVFS_SETINTERFACE, &alt) && control(fd, 1)) {
        result = capture(fd);
        control(fd, 2);
    }
    ioctl(fd, USBDEVFS_RELEASEINTERFACE, &iface);
    close(fd);
    return result;
}
