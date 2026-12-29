#!/usr/bin/env bash
# Run from the extracted FFmpeg 9.1 source directory in a 64-bit MSYS2 UCRT64 shell.
# Install GCC, Make, NASM, pkgconf, zlib, libx264 and x265 from the same toolchain.
# The output path must be new. This script does not replace the running client's DLLs.
set -euo pipefail
out=${1:?Pass an unused output directory}
prefix=${MINGW_PREFIX:-/ucrt64}
test -f ffbuild/common.mak
test ! -e "$out"
./configure --target-os=mingw32 \
    --arch=x86_64 \
    --enable-shared \
    --disable-static \
    --disable-autodetect \
    --disable-everything \
    --disable-network \
    --disable-doc \
    --disable-debug \
    --disable-ffplay \
    --enable-gpl \
    --enable-libx264 \
    --enable-libx265 \
    --enable-zlib \
    --enable-small \
    --enable-protocol=file,pipe,fd \
    --enable-indev=lavfi \
    --enable-demuxer=mov,avi,h264,hevc,mpegts,mpegps,m4v,mjpeg,matroska,flv,asf,rawvideo,pcm_alaw,pcm_mulaw,pcm_s16le,pcm_s16be,aac,ac3,wav,mp3,ogg,image2,image2pipe,amr,flac \
    --enable-muxer=mp4,mov,avi,h264,hevc,mpegts,rawvideo,pcm_alaw,pcm_mulaw,pcm_s16le,wav,image2,image2pipe,null,adts \
    --enable-decoder=h264,hevc,mpeg4,mpeg1video,mpeg2video,mjpeg,mjpegb,h263,msmpeg4v2,msmpeg4v3,wmv1,wmv2,wmv3,vc1,vp8,vp9,flv,rawvideo,wrapped_avframe,png,bmp,pcm_alaw,pcm_mulaw,pcm_s16le,pcm_s16be,pcm_u8,pcm_s24le,pcm_s32le,pcm_f32le,aac,aac_latm,ac3,eac3,mp2,mp3,mp3float,opus,vorbis,flac,wmav1,wmav2,adpcm_ima_wav,adpcm_ms,adpcm_g726,adpcm_g726le,amrnb,amrwb \
    --enable-encoder=libx264,libx265,aac,rawvideo,wrapped_avframe,pcm_alaw,pcm_mulaw,pcm_s16le,png,mjpeg,mpeg4 \
    --enable-parsers \
    --enable-bsfs \
    --enable-filter=scale,pad,crop,format,transpose,hflip,vflip,rotate,fps,aresample,asetpts,setpts,trim,atrim,anull,null,buffer,buffersink,abuffer,abuffersink,volume,split,asplit,pan,sine,anullsrc,testsrc,testsrc2,color,setsar,setdar,amix,aformat,channelsplit,amerge
make -j"${JOBS:-8}"
mkdir -p "$out/bin"
cp ffmpeg.exe ffprobe.exe libav*/*-[0-9]*.dll libsw*/*-[0-9]*.dll "$out/bin/"
cp "$prefix"/bin/{libx264-*.dll,libx265-*.dll,libz-1.dll,libstdc++-6.dll,libgcc_s_seh-1.dll,libwinpthread-1.dll} "$out/bin/"
strip --strip-unneeded "$out"/bin/av*.dll "$out"/bin/sw*.dll
cp COPYING.GPLv2 "$out/LICENSE"
{
    echo "FFmpeg https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz"
    echo "MSYS2 https://repo.msys2.org/mingw/sources/"
    "$out/bin/ffmpeg.exe" -version
    "$out/bin/ffprobe.exe" -version
    for notice in zlib/LICENSE libwinpthread/COPYING libstdc++/COPYING.RUNTIME libstdc++/COPYING3; do
        echo
        echo "$notice"
        cat "$prefix/share/licenses/$notice"
    done
} > "$out/README.txt"

