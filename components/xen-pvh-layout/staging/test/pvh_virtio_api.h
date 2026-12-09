/* The public calls that run_api() of pvh_virtio_test.c makes, in pvh_virtio_api.c */
enum api_call { API_SAVE, API_SUSPEND, API_REMUS, API_RESTORE,
                API_SOFT_RESET };

/* dc is the guest's configuration, for API_RESTORE and API_SOFT_RESET */
int api_call(libxl_ctx *ctx, enum api_call call, uint32_t domid,
             libxl_domain_config *dc);
