// Guest-side virtio-gpu uAPI probe: virtgpu-capset-probe [NODE] [CAPSET]
// Checks the DRM driver name and GETPARAMs, fetches CAPSET with GET_CAPS (a
// synchronous GET_CAPSET round trip to the device) and creates a context for it with
// CONTEXT_INIT. Exit status 0 only if every required step succeeds.
#include <drm/drm.h>
#include <drm/virtgpu_drm.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static const struct {
    const char *name;
    uint32_t id;
    int needs_host_visible_blobs;
} capsets[] = {
    {"virgl", 1, 0}, {"virgl2", 2, 0}, {"venus", 4, 1}, {"cross-domain", 5, 1}, {"drm", 6, 1},
};

struct cross_domain_caps {
    uint32_t version;
    uint32_t supported_channels;
    uint32_t supports_dmabuf;
    uint32_t supports_external_gpu_memory;
};

static int getparam(int fd, uint64_t param, int *value)
{
    struct drm_virtgpu_getparam gp = {.param = param, .value = (uintptr_t)value};
    return ioctl(fd, DRM_IOCTL_VIRTGPU_GETPARAM, &gp);
}

int main(int argc, char **argv)
{
    const char *path = argc > 1 ? argv[1] : "/dev/dri/renderD128";
    const char *wanted = argc > 2 ? argv[2] : "cross-domain";
    int cs = -1;
    for (size_t i = 0; i < sizeof(capsets) / sizeof(capsets[0]); i++)
        if (strcmp(capsets[i].name, wanted) == 0)
            cs = (int)i;
    if (cs < 0) {
        printf("PROBE unknown capset '%s'\n", wanted);
        return 2;
    }

    int fd = open(path, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        printf("PROBE open %s: %s\n", path, strerror(errno));
        return 1;
    }
    char name[64] = {0};
    struct drm_version ver = {.name = name, .name_len = sizeof(name) - 1};
    if (ioctl(fd, DRM_IOCTL_VERSION, &ver) != 0 || strcmp(name, "virtio_gpu") != 0) {
        printf("PROBE driver check failed: name='%s' errno=%s\n", name, strerror(errno));
        return 1;
    }
    printf("PROBE node=%s driver=%s %d.%d.%d capset=%s(%u)\n", path, name, ver.version_major,
           ver.version_minor, ver.version_patchlevel, wanted, capsets[cs].id);

    const struct {
        uint64_t id;
        const char *name;
        int required;
    } params[] = {
        {VIRTGPU_PARAM_3D_FEATURES, "3D_FEATURES", 1},
        {VIRTGPU_PARAM_CAPSET_QUERY_FIX, "CAPSET_QUERY_FIX", 0},
        {VIRTGPU_PARAM_RESOURCE_BLOB, "RESOURCE_BLOB", capsets[cs].needs_host_visible_blobs},
        {VIRTGPU_PARAM_HOST_VISIBLE, "HOST_VISIBLE", capsets[cs].needs_host_visible_blobs},
        {VIRTGPU_PARAM_CROSS_DEVICE, "CROSS_DEVICE", 0},
        {VIRTGPU_PARAM_CONTEXT_INIT, "CONTEXT_INIT", 1},
    };
    int failures = 0;
    for (size_t i = 0; i < sizeof(params) / sizeof(params[0]); i++) {
        int value = 0;
        if (getparam(fd, params[i].id, &value) != 0) {
            printf("PROBE param %s: error %s\n", params[i].name, strerror(errno));
            failures += params[i].required;
            continue;
        }
        printf("PROBE param %s=%d%s\n", params[i].name, value, params[i].required ? " (required)" : "");
        if (params[i].required && value != 1)
            failures++;
    }

    int mask = 0;
    if (getparam(fd, VIRTGPU_PARAM_SUPPORTED_CAPSET_IDs, &mask) != 0) {
        printf("PROBE param SUPPORTED_CAPSET_IDs: error %s\n", strerror(errno));
        return 1;
    }
    printf("PROBE param SUPPORTED_CAPSET_IDs=0x%x:", mask);
    for (size_t i = 0; i < sizeof(capsets) / sizeof(capsets[0]); i++)
        if (mask & (1 << capsets[i].id))
            printf(" %s(%u)", capsets[i].name, capsets[i].id);
    printf("\n");
    if (!(mask & (1 << capsets[cs].id))) {
        printf("PROBE_RESULT FAIL capset %s not offered\n", wanted);
        return 1;
    }

    union {
        struct cross_domain_caps xd;
        uint32_t words[1024];
    } caps;
    memset(&caps, 0, sizeof(caps));
    struct drm_virtgpu_get_caps gc = {
        .cap_set_id = capsets[cs].id,
        .cap_set_ver = 0,
        .addr = (uintptr_t)&caps,
        .size = sizeof(caps),
    };
    if (ioctl(fd, DRM_IOCTL_VIRTGPU_GET_CAPS, &gc) != 0) {
        printf("PROBE get_caps(%s): error %s\n", wanted, strerror(errno));
        failures++;
    } else if (capsets[cs].id == 5) {
        printf("PROBE get_caps(cross-domain): version=%u supported_channels=0x%x "
               "supports_dmabuf=%u supports_external_gpu_memory=%u\n",
               caps.xd.version, caps.xd.supported_channels, caps.xd.supports_dmabuf,
               caps.xd.supports_external_gpu_memory);
    } else {
        printf("PROBE get_caps(%s): first words %08x %08x %08x %08x\n", wanted, caps.words[0],
               caps.words[1], caps.words[2], caps.words[3]);
    }

    struct drm_virtgpu_context_set_param ctx_params[] = {
        {VIRTGPU_CONTEXT_PARAM_CAPSET_ID, capsets[cs].id},
        {VIRTGPU_CONTEXT_PARAM_NUM_RINGS, 2},
    };
    struct drm_virtgpu_context_init ci = {
        .num_params = sizeof(ctx_params) / sizeof(ctx_params[0]),
        .ctx_set_params = (uintptr_t)ctx_params,
    };
    if (ioctl(fd, DRM_IOCTL_VIRTGPU_CONTEXT_INIT, &ci) != 0) {
        printf("PROBE context_init(%s): error %s\n", wanted, strerror(errno));
        failures++;
    } else {
        printf("PROBE context_init(%s, num_rings=2): ok\n", wanted);
    }

    close(fd);
    printf("PROBE_RESULT %s failures=%d\n", failures ? "FAIL" : "PASS", failures);
    return failures ? 1 : 0;
}
