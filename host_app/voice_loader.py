"""Memory-bounded loading for local VoxCPM2 2.0.3 weights on Windows CUDA."""
from pathlib import Path


def load_local(path):
    import torch
    from safetensors import safe_open
    from transformers import LlamaTokenizerFast
    from voxcpm import VoxCPM
    from voxcpm.model.voxcpm2 import VoxCPM2Model, VoxCPMConfig, AudioVAEV2

    root = Path(path)
    cfg = VoxCPMConfig.model_validate_json((root/'config.json').read_text(encoding='utf8'))
    if cfg.dtype != 'bfloat16' or not torch.cuda.is_bf16_supported():
        raise RuntimeError('分批加载需要支持 BF16 的 CUDA 显卡及 VoxCPM2 BF16 权重。')
    tokenizer = LlamaTokenizerFast.from_pretrained(str(root), local_files_only=True)
    vae = AudioVAEV2(config=cfg.audio_vae_config)

    class MatricesOnGPU(torch.overrides.TorchFunctionMode):
        # Limit placement to this thread and this constructor. Preserve FP32 buffers.
        def __torch_function__(self, func, types, args=(), kwargs=None):
            opts = dict(kwargs or {})
            if (func is torch.empty and args and isinstance(args[0], (tuple, list))
                    and len(args[0]) == 2 and opts.get('device') is None
                    and opts.get('dtype') is None):
                opts.update(device='cuda', dtype=torch.bfloat16)
            return func(*args, **opts)

    with MatricesOnGPU():
        network = VoxCPM2Model(cfg, tokenizer, vae, device='cuda')
    network.to(device='cuda', dtype=torch.bfloat16)
    network.audio_vae.float()
    checkpoint = torch.load(root/'audiovae.pth', map_location='cpu', weights_only=True)
    network.audio_vae.load_state_dict(checkpoint.get('state_dict', checkpoint))
    del checkpoint

    state = network.state_dict()
    expected = {k for k in state if not k.startswith('audio_vae.')}
    with safe_open(str(root/'model.safetensors'), framework='pt', backend='pread') as source:
        actual = set(source.keys())
        if actual != expected:
            raise RuntimeError(f'VoxCPM2 权重与运行库不匹配，缺失 {sorted(expected-actual)[:3]}，多余 {sorted(actual-expected)[:3]}')
        for key in source.keys():
            tensor = source.get_tensor(key)
            if state[key].shape != tensor.shape:
                raise RuntimeError('模型参数形状不匹配 '+key)
            state[key].copy_(tensor)
            del tensor
    # Use the same inference methods as VoxCPM.from_pretrained, without a second load.
    engine = VoxCPM.__new__(VoxCPM)
    engine.tts_model = network.eval()
    engine.denoiser = None
    engine.text_normalizer = None
    return engine
