# iOS in-process QEMU runner

The previous runner attempted to launch QEMU by calling `fork()`. That failed
on the target iOS installation with `Operation not permitted`.

The replacement in `Sources/WearQemuProcess.c` uses the lifecycle exported by
the pinned UTM QEMU shared library:

1. Load `libqemu-arm-softmmu.dylib` with `dlopen`.
2. Require the exported `qemu_init`, `qemu_main_loop`, and `qemu_cleanup`
   functions. A `main()`-only library is rejected because calling it may call
   `exit()` and terminate the host app.
3. Copy the QEMU argument vector into memory owned by the runner.
4. Call `qemu_init`, `qemu_main_loop`, and `qemu_cleanup` on a dedicated
   pthread, never on the SwiftUI/main thread.
5. Keep the dylib loaded until the QEMU thread has completed and is joined.

The Swift runtime sends QMP `quit` before waiting for the worker thread. If the
QMP handshake is not ready, the app does not pretend that the VM has stopped.
If shutdown times out, the native runner retains its live thread and dylib
rather than unloading code that may still be executing.

## UART

The guest serial port no longer uses `-serial stdio`: redirecting process-wide
stdout/stderr would interfere with the iOS app. QEMU instead uses
`-serial file:<guest-serial.log>`; Swift polls the file and forwards newly
written bytes to `WearBootLogStore`.

## Verification status

This is an implementation path, not evidence that the guest boots. The macOS
CI runner must compile the native bridge and pass its lifecycle tests. The
runtime-enabled IPA must then be installed on the iPhone and checked for:

- QMP greeting and successful `qmp_capabilities` handshake;
- UART output from the actual guest;
- a real guest framebuffer frame, not the local placeholder;
- a graceful QMP `quit` and worker-thread cleanup;
- Android userspace readiness.

A successful native build or QEMU main-loop startup alone does not establish
Android Wear compatibility or a successful API 20 boot.
