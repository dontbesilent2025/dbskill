# source 本文件，把缓存目录里的 ffmpeg / ffprobe 加进 PATH。
_DBS_VIO_CACHE="${DBS_VIO_CACHE:-$HOME/.cache/dbs-video-info-overlay/tools}"
_DBS_VIO_FP=$(ls -d "$_DBS_VIO_CACHE"/node_modules/@ffprobe-installer/darwin-* 2>/dev/null | head -1)
export PATH="$_DBS_VIO_CACHE/node_modules/ffmpeg-static:${_DBS_VIO_FP:-}:$PATH"
unset _DBS_VIO_CACHE _DBS_VIO_FP
