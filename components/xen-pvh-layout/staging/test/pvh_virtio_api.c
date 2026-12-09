/*
 * The public save, suspend, Remus, restore and soft reset calls of run_api()
 * in pvh_virtio_test.c, made as a toolstack such as xl makes them: this file
 * includes libxl.h, not libxl_internal.h, which marks these calls as not for
 * use within libxl.
 */
#include <fcntl.h>
#include <stdlib.h>
#include <libxl.h>

#include "pvh_virtio_api.h"

int api_call(libxl_ctx *ctx, enum api_call call, uint32_t domid,
             libxl_domain_config *dc)
{
    libxl_domain_restore_params params;
    libxl_domain_remus_info info;
    uint32_t new_domid;
    int fd;

    switch (call) {
    case API_SAVE:
        fd = open("/dev/null", O_WRONLY);
        return libxl_domain_suspend(ctx, domid, fd, 0, NULL);
    case API_SUSPEND:
        return libxl_domain_suspend_only(ctx, domid, NULL);
    case API_REMUS:
        /* No network or disk buffering: no scripts */
        libxl_domain_remus_info_init(&info);
        libxl_defbool_set(&info.colo, false);
        libxl_defbool_set(&info.allow_unsafe, true);
        libxl_defbool_set(&info.netbuf, false);
        libxl_defbool_set(&info.diskbuf, false);
        fd = open("/dev/null", O_WRONLY);
        return libxl_domain_remus_start(ctx, &info, domid, fd, -1, NULL);
    case API_RESTORE:
        libxl_domain_restore_params_init(&params);
        params.checkpointed_stream = LIBXL_CHECKPOINTED_STREAM_NONE;
        params.stream_version = 2;
        fd = open("/dev/null", O_RDONLY);
        return libxl_domain_create_restore(ctx, dc, &new_domid, fd, -1,
                                           &params, NULL, NULL);
    case API_SOFT_RESET:
        return libxl_domain_soft_reset(ctx, dc, domid, NULL, NULL);
    }
    abort();
}
