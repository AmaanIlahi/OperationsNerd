"""Inference primitives extracted from the tagged Pre7 implementation.

See README.md for upstream origins. All weights are verified before loading.
"""
from copy import deepcopy
from functools import lru_cache
import json
from time import perf_counter_ns

from .frozen import MINISTRAL, MODEL, SPEC, WEIGHTS, digest


def generation_prompt(tokenizer, messages):
    return tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_dict=False, enable_thinking=False)


def grammar_tokenizer(tokenizer, model, eos_ids):
    from llguidance.hf import from_tokenizer

    config = json.loads((model / "config.json").read_bytes())
    return from_tokenizer(tokenizer, n_vocab=config["text_config"]["vocab_size"], eos_token=sorted(eos_ids))


def masked_logits(matcher, eos_token, logits):
    import mlx.core as mx
    import numpy as np

    if matcher.is_accepting():
        # MLX computes one token ahead, including when the prior token is EOS.
        mask = mx.arange(logits.shape[-1]) == eos_token
    else:
        allowed = np.frombuffer(matcher.compute_logit_bias(), dtype=np.uint8) != 0
        if len(allowed) != logits.shape[-1] or not allowed.any():
            raise RuntimeError(f"Invalid decoding mask: {matcher.get_error() or 'empty or mismatched vocabulary'}")
        mask = mx.array(allowed)
    return mx.where(mask, logits, -float("inf"))


def constrained_logits(grammar_tokens, grammar):
    from llguidance import LLMatcher

    matcher = LLMatcher(grammar_tokens, grammar)
    started = False

    def process(tokens, logits):
        nonlocal started
        if started and not matcher.is_accepting() and not matcher.consume_token(tokens[-1].item()):
            raise RuntimeError(f"Constrained decoder rejected a generated token: {matcher.get_error()}")
        started = True
        return masked_logits(matcher, grammar_tokens.eos_token, logits)

    return process


def project(original, state):
    import mlx.core as mx
    import mlx.nn as nn

    class Projection(nn.Module):
        def __init__(self):
            super().__init__()
            self.base = original
            self.center = mx.array(state['center'])
            self.scale = mx.array(state['scale'])
            self.weights = mx.array(state['weights'])
            self.tokens = mx.array(state['tokens'])
            self.freeze()

        def __call__(self, x):
            logits = self.base(x)
            features = (x.astype(mx.float32) - self.center) / self.scale
            delta = features @ self.weights[:-1] + self.weights[-1]
            delta = delta - delta.mean(axis=-1, keepdims=True)
            logits[..., self.tokens] = (logits[..., self.tokens] + delta).astype(logits.dtype)
            return logits

    return Projection()


def specialize(model, path):
    """Keep original quantized projections. No merging or changes to the base."""
    from mlx_lm.tuner.utils import load_adapters
    from mlx_lm.tuner.lora import LoRALinear
    load_adapters(model, str(path))
    model.eval()
    layers = [(module, key, value) for _, module in model.named_modules()
              for key, value in module.items() if isinstance(value, LoRALinear)]
    config = json.loads((path / 'adapter_config.json').read_bytes())
    if not layers or len(layers) != config['num_layers'] * len(config['lora_parameters']['keys']):
        raise ValueError('Unexpected adapter layers')

    def activate(enabled):
        for parent, key, adapted in layers:
            parent[key] = adapted if enabled else adapted.linear
    return activate


class Decoder:
    """A serial consumer owns the one mutable MLX model."""

    def __init__(self):
        import mlx.core as mx
        from mlx_lm import load
        import numpy as np

        mx.random.seed(41)
        self.model, self.tokenizer = load(str(MODEL), tokenizer_config={
            'trust_remote_code': False, 'local_files_only': True})
        self.vocab = grammar_tokenizer(self.tokenizer._tokenizer, MODEL, self.tokenizer.eos_token_ids)
        self.activate = specialize(self.model, WEIGHTS)
        self.activate(False)
        self.net = self.model.language_model
        self.original = self.net.lm_head
        self.heads = {}
        for task in ('output', 'relation'):
            with np.load(WEIGHTS / f'{task}.npz', allow_pickle=False) as state:
                self.heads[task] = project(self.original, dict(state))

    @lru_cache(maxsize=3)
    def prefix_cache(self, prefix):
        import mlx.core as mx
        from mlx_lm.models.cache import make_prompt_cache

        cache = make_prompt_cache(self.model)
        self.model(mx.array([prefix]), cache=cache)
        mx.eval([layer.state for layer in cache])
        return cache

    def __call__(self, task, body):
        coverage = task == 'coverage'
        try:
            self.activate(coverage)
            self.net.lm_head = self.heads.get(task, self.original)
            if coverage:
                self.prefix_cache.cache_clear()
            return self.generate(body)
        finally:
            self.net.lm_head = self.original
            self.activate(False)
            if coverage:
                self.prefix_cache.cache_clear()

    def generate(self, body):
        from llguidance import LLMatcher
        from mlx_lm import stream_generate
        from mlx_lm.sample_utils import make_sampler

        start = perf_counter_ns()
        messages = body['messages']
        tokens = generation_prompt(self.tokenizer, messages)
        budget = min(384, int(body.get('options', {}).get('num_predict', 96)))
        if budget < 1 or len(tokens) + budget > 8192:
            raise ValueError('Invalid generation budget')
        cache = None
        # Keep only static, pinned system instructions in the cross-turn cache.
        if digest(messages[0]['content']) in (SPEC['prompts']['plan'], SPEC['prompts']['verify'],
                                               *SPEC['static_prefixes']):
            prefix = generation_prompt(self.tokenizer, messages[:1])
            if tokens[:len(prefix)] == prefix and len(tokens) > len(prefix):
                cache = deepcopy(self.prefix_cache(tuple(prefix)))
                tokens = tokens[len(prefix):]
        grammar = LLMatcher.grammar_from_json_schema(body['format'])
        output = []
        for part in stream_generate(self.model, self.tokenizer, tokens, max_tokens=budget,
                                    sampler=make_sampler(temp=0), prompt_cache=cache,
                                    logits_processors=[constrained_logits(self.vocab, grammar)]):
            output.append(part.text)
        return {'model': MINISTRAL, 'done_reason': part.finish_reason,
                'message': {'content': ''.join(output)}, 'total_duration': perf_counter_ns() - start}
