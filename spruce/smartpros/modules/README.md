# Smart Pro S zram modules

`zsmalloc.ko` and `zram.ko` are built for the stock Smart Pro S kernel (5.15.147, firmware 1.0.2). That kernel
has no zsmalloc of its own, so a zsmalloc.ko built the ordinary way counts its pages into the kernel's free-CMA
counter (`NR_FREE_CMA_PAGES`), and once zram holds data the GPU driver's allocations end in an OOM kill.
`nr-zspages-only-when-builtin-5.15.patch` keeps that count out of a module build, as #1705 did for the A133P
modules. The lzo modules are not rebuilt here.

## Source (GPL-2.0)

- kernel: https://gitlab.com/t527_tina5.0_aiot_sdk/kernel, branch `allwinner-aiot-linux-5.15`, commit
  `a53a690b34d19b898f2b1b0a74cbf215d25674e2`
- BSP: https://gitlab.com/t527_tina5.0_aiot_sdk/allwinner-bsp, commit `8104981c99029f02dc9264fe5cc8f0c22e9711a1`,
  linked into the kernel tree as `bsp/`
- config: the unit's `/proc/config.gz`, plus `ZSMALLOC=m`, `ZRAM=m` and `CRYPTO_LZO=m`
- toolchain: Arm GNU Toolchain 10.3-2021.07 (`aarch64-none-linux-gnu`)

## Build

In the kernel tree:

```sh
ln -s ../allwinner-bsp bsp
patch -p1 < nr-zspages-only-when-builtin-5.15.patch
export ARCH=arm64 CROSS_COMPILE=aarch64-none-linux-gnu- LOCALVERSION= KBUILD_MODPOST_WARN=1 \
    BSP_TOP=bsp/ LICHEE_BSP_DIR="$PWD/bsp" LICHEE_KERN_DIR="$PWD"
zcat config.gz > .config
scripts/config --module ZSMALLOC --module ZRAM --module CRYPTO_LZO
make olddefconfig
make modules_prepare
make KBUILD_BUILTIN= mm/zsmalloc.ko drivers/block/zram/zram.ko
"${CROSS_COMPILE}strip" --strip-debug mm/zsmalloc.ko drivers/block/zram/zram.ko
```

No vmlinux is built, so modpost warns that the kernel's symbols are undefined. Both modules carry vermagic
`5.15.147 SMP preempt mod_unload aarch64`, the same as the firmware's own modules.
