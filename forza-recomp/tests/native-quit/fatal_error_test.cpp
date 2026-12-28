// No game or profile. An empty stack and synthetic registers reach the actual stop hook.
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#if FORZA_TITLE_UPDATE == 4
REX_EXTERN(sub_82CC9750);
#else
REX_EXTERN(sub_82C09F00);
#endif

int main(int argc, char** argv) {
  if (argc != 2) return 1;
  rex::LogConfig config;
  config.default_level = spdlog::level::critical;
  config.flush_level = spdlog::level::off;  // rely on the hook's explicit flush before _Exit
  config.log_file = argv[1];
  rex::InitLogging(config);

  PPCContext ctx{};
  ctx.r3.u32 = 1;
  ctx.r4.u32 = 2;
  ctx.r5.u32 = 3;
  ctx.r6.u32 = 4;
  ctx.lr = 0x8255EF64;
  uint8_t unused = 0;
#if FORZA_TITLE_UPDATE == 4
  sub_82CC9750(ctx, &unused);
#else
  sub_82C09F00(ctx, &unused);
#endif
  return 2;
}
