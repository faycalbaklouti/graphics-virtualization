#!/usr/bin/env python3
p_hdr = "/srv/t4/work/vtest-src/virglrenderer/vtest/vtest_protocol.h"
s = open(p_hdr).read()
if "#define VTEST_PROTOCOL_VERSION 4" in s:
    s = s.replace("#define VTEST_PROTOCOL_VERSION 4", "#define VTEST_PROTOCOL_VERSION 5", 1)
    open(p_hdr, "w").write(s)
assert "#define VTEST_PROTOCOL_VERSION 5" in open(p_hdr).read()

p_ren = "/srv/t4/work/vtest-src/virglrenderer/vtest/vtest_renderer.c"
s = open(p_ren).read()

old_block = """   ret = virgl_renderer_resource_create_blob(&args);
   if (ret) {
      if (fd >= 0)
         close(fd);
      vtest_unref_resource(res);
      return report_failed_call("virgl_renderer_resource_create_blob", ret);
   }

   /* export blob */
   if (args.blob_mem == VIRGL_RENDERER_BLOB_MEM_HOST3D) {
      uint32_t fd_type;
      ret = virgl_renderer_resource_export_blob(res->res_id, &fd_type, &fd);
      if (ret) {
         vtest_unref_resource(res);
         return report_failed_call("virgl_renderer_resource_export_blob", ret);
      }
      if (fd_type != VIRGL_RENDERER_BLOB_FD_TYPE_DMABUF &&
          fd_type != VIRGL_RENDERER_BLOB_FD_TYPE_SHM) {
         close(fd);
         vtest_unref_resource(res);
         return report_failed_call("virgl_renderer_resource_export_blob", -EINVAL);
      }
   }

   virgl_renderer_ctx_attach_resource(ctx->ctx_id, res->res_id);

   resp_buf[VTEST_CMD_LEN] = 1;
   resp_buf[VTEST_CMD_ID] = VCMD_RESOURCE_CREATE_BLOB;
   resp_buf[VTEST_CMD_DATA_START] = res->res_id;
   ret = vtest_block_write(ctx->out_fd, resp_buf, sizeof(resp_buf));
   if (ret < 0) {
      close(fd);
      vtest_unref_resource(res);
      return ret;
   }

   ret = vtest_send_fd(ctx->out_fd, fd);
   if (ret < 0) {
      close(fd);
      vtest_unref_resource(res);
      return report_failed_call("vtest_send_fd", ret);
   }

   /* Closing the file descriptor does not unmap the region. */
   close(fd);"""

new_block = """   ret = virgl_renderer_resource_create_blob(&args);
   if (ret) {
      if (fd >= 0)
         close(fd);
      vtest_unref_resource(res);
      if (ctx->protocol_version >= 5) {
         resp_buf[VTEST_CMD_LEN] = 1;
         resp_buf[VTEST_CMD_ID] = VCMD_RESOURCE_CREATE_BLOB;
         resp_buf[VTEST_CMD_DATA_START] = 0;
         return vtest_block_write(ctx->out_fd, resp_buf, sizeof(resp_buf));
      }
      return report_failed_call("virgl_renderer_resource_create_blob", ret);
   }

   bool need_fd = true;
   if (ctx->protocol_version >= 5 && args.blob_mem == VIRGL_RENDERER_BLOB_MEM_HOST3D) {
      need_fd = (args.blob_flags & (VIRGL_RENDERER_BLOB_FLAG_USE_MAPPABLE |
                                    VIRGL_RENDERER_BLOB_FLAG_USE_SHAREABLE)) != 0;
   }

   /* export blob */
   if (args.blob_mem == VIRGL_RENDERER_BLOB_MEM_HOST3D && need_fd) {
      uint32_t fd_type;
      ret = virgl_renderer_resource_export_blob(res->res_id, &fd_type, &fd);
      if (ret) {
         vtest_unref_resource(res);
         return report_failed_call("virgl_renderer_resource_export_blob", ret);
      }
      if (fd_type != VIRGL_RENDERER_BLOB_FD_TYPE_DMABUF &&
          fd_type != VIRGL_RENDERER_BLOB_FD_TYPE_SHM) {
         close(fd);
         vtest_unref_resource(res);
         return report_failed_call("virgl_renderer_resource_export_blob", -EINVAL);
      }
   }

   virgl_renderer_ctx_attach_resource(ctx->ctx_id, res->res_id);

   resp_buf[VTEST_CMD_LEN] = 1;
   resp_buf[VTEST_CMD_ID] = VCMD_RESOURCE_CREATE_BLOB;
   resp_buf[VTEST_CMD_DATA_START] = res->res_id;
   ret = vtest_block_write(ctx->out_fd, resp_buf, sizeof(resp_buf));
   if (ret < 0) {
      if (fd >= 0)
         close(fd);
      vtest_unref_resource(res);
      return ret;
   }

   if (need_fd) {
      ret = vtest_send_fd(ctx->out_fd, fd);
      if (ret < 0) {
         if (fd >= 0)
            close(fd);
         vtest_unref_resource(res);
         return report_failed_call("vtest_send_fd", ret);
      }
      /* Closing the file descriptor does not unmap the region. */
      close(fd);
   }"""

if old_block in s:
    s = s.replace(old_block, new_block, 1)
    open(p_ren, "w").write(s)
    print("PATCHED_VTEST_PROTOCOL_5=YES")
elif "ctx->protocol_version >= 5" in s:
    print("PATCHED_VTEST_PROTOCOL_5=ALREADY")
else:
    raise SystemExit("FAILED_TO_MATCH_VTEST_BLOCK")
