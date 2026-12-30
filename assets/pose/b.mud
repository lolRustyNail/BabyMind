[basic]
type = axmodel
model_npu = unsupported-full-mode.axmodel
model_vnpu = b.axmodel

[extra]
model_type = yolo11
type = pose
input_type = rgb
labels = person

input_cache = true
output_cache = true
input_cache_flush = false
output_cache_inval = true

# we already fused preprocess in axmodel, so mean and scale not used here, just leave it 0 and 1,
mean = 0,0,0
scale = 1,1,1


