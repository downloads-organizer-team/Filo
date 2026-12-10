"""Optional: a small generative model writes the folder name from the files' text.

Two ways to run the model, tried in this order:

1. onnxruntime (recommended on Windows). The same Microsoft-signed runtime that
   runs the embedding model, so Smart App Control lets it load. Put an ONNX
   decoder export (onnx-community/Qwen2.5-0.5B-Instruct, model_quantized.onnx,
   about 0.5 GB) with its tokenizer.json and config.json in models/namer/.
   tools/get_namer_model.ps1 downloads exactly that.
2. llama-cpp-python with a .gguf file in the same folder.

Whatever the model answers, the name is accepted only when it is short and every
word in it appears in the files (or in the phrase found in them), so the model
cannot invent a topic. Greedy decoding gives the same name on every run.
"""
import json
import re

from organizer import APP_ROOT

MAX_TOKENS = 24
SYSTEM = "You are a helpful assistant."
# Small models follow short English instructions better than Korean ones, and an
# answer prefilled with an opening quote keeps them from writing a sentence.
PROMPT = ("{files}\n\nThese files belong in one folder. Give the folder a short name (2-4 words) "
          "using words that appear in the files. Answer with the name only.")
PREFILL = 'Folder name: "'


def model_dirs():
    from organizer.files import storage
    return [APP_ROOT / "models" / "namer", storage.HOME / "Models" / "namer"]


def onnx_model():
    """(model.onnx, folder) of an ONNX decoder export with its tokenizer, or None."""
    for folder in model_dirs():
        if not folder.is_dir() or not (folder / "tokenizer.json").is_file() or not (folder / "config.json").is_file():
            continue
        found = sorted(p for p in folder.rglob("*.onnx") if p.is_file())
        preferred = [p for p in found if p.stem in ("model_quantized", "model_int8", "model_q4", "model")]
        if found:
            return (preferred or found)[0], folder
    return None


def model_file():
    for folder in model_dirs():
        if folder.is_dir():
            found = sorted(folder.glob("*.gguf"))
            if found:
                return found[0]
    return None


def status():
    onnx = onnx_model()
    if onnx is not None:
        try:
            import onnxruntime  # noqa: F401
            import tokenizers  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            return False, "이름 짓기 모델을 쓰려면 AI 모델과 같은 구성요소가 필요합니다 (python -m pip install -r requirements-ai.txt)."
        except Exception as error:
            return False, f"onnxruntime을 불러오지 못했습니다 ({type(error).__name__})."
        return True, f"작은 생성형 모델({onnx[1].name}\\{onnx[0].name})이 파일 내용을 읽고 폴더 이름을 짓습니다. 파일에 없는 단어가 든 이름은 쓰지 않습니다."
    if model_file() is None:
        return False, "이름 짓기 모델이 없습니다. tools\\get_namer_model.ps1로 받을 수 있습니다 (약 0.5GB, 선택)."
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        return False, "GGUF 모델을 쓰려면 llama-cpp-python 설치가 필요합니다. ONNX 모델(tools\\get_namer_model.ps1)을 권장합니다."
    except Exception as error:
        # Windows Smart App Control blocks unsigned DLLs such as llama.dll (WinError 4551).
        if "4551" in str(error):
            return False, "Windows 스마트 앱 컨트롤이 llama-cpp-python의 DLL을 차단합니다. ONNX 모델(tools\\get_namer_model.ps1)을 쓰세요."
        return False, f"llama-cpp-python을 불러오지 못했습니다 ({type(error).__name__})."
    return True, f"작은 생성형 모델({model_file().name})이 파일 내용을 읽고 폴더 이름을 짓습니다."


def allowed(name, phrase, texts):
    from organizer.analysis.content_names import words
    name = re.sub(r"[\"'`“”‘’<>:/\\|?*.\n]", " ", name).strip()
    name = " ".join(name.split())
    if not name or len(name) > 30 or not any(c.isalpha() for c in name):
        return ""
    known = set(words(phrase))
    for text in texts:
        known.update(words(text))
    known = {w.casefold() for w in known}
    pool = " ".join(texts).casefold() + " " + phrase.casefold()
    for word in words(name):
        if word.casefold() not in known and word.casefold() not in pool:
            return ""
    return name


class OnnxGenerator:
    """Greedy decoding for decoder-only ONNX exports with a key/value cache
    (the layout used by Optimum and transformers.js: input_ids, attention_mask,
    position_ids, past_key_values.N.key/value -> logits, present.N.key/value)."""

    def __init__(self, path, folder):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        try:
            generation = json.loads((folder / "generation_config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            generation = {}
        self.kind = config.get("model_type", "")
        eos = generation.get("eos_token_id", config.get("eos_token_id"))
        self.eos = set(eos if isinstance(eos, list) else [eos] if eos is not None else [])
        for token in ("<|im_end|>", "<|endoftext|>", "<end_of_turn>", "<eos>", "</s>"):
            found = self.tokenizer.token_to_id(token)
            if found is not None:
                self.eos.add(found)
        self.inputs = {i.name: i for i in self.session.get_inputs()}
        self.past = [name for name in self.inputs if name.startswith("past_key_values")]
        heads = config.get("num_key_value_heads") or config.get("num_attention_heads")
        size = config.get("head_dim") or config["hidden_size"] // config["num_attention_heads"]
        self.cache_shape = (1, heads, 0, size)

    def template(self, prompt):
        if self.kind.startswith("gemma"):
            return f"<bos><start_of_turn>user\n{prompt}<end_of_turn>\n<start_of_turn>model\n"
        if self.kind.startswith("llama"):
            return ("<|begin_of_text|><|start_header_id|>user<|end_header_id|>\n\n" + prompt
                    + "<|eot_id|><|start_header_id|>assistant<|end_header_id|>\n\n")
        return f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n"

    def dtype(self, name):
        kind = self.inputs[name].type
        return self.np.float16 if "float16" in kind else self.np.float32

    def generate(self, prompt, limit=MAX_TOKENS, prefill=""):
        np = self.np
        ids = self.tokenizer.encode(self.template(prompt) + prefill, add_special_tokens=False).ids
        cache = {name: np.zeros(self.cache_shape, dtype=self.dtype(name)) for name in self.past}
        step, seen, made = ids, 0, []
        for _ in range(limit):
            total = seen + len(step)
            feed = {"input_ids": np.array([step], dtype=np.int64)}
            if "attention_mask" in self.inputs:
                feed["attention_mask"] = np.ones((1, total), dtype=np.int64)
            if "position_ids" in self.inputs:
                feed["position_ids"] = np.arange(seen, total, dtype=np.int64)[None, :]
            if "use_cache_branch" in self.inputs:
                feed["use_cache_branch"] = np.array([seen > 0])
            feed.update(cache)
            names = [o.name for o in self.session.get_outputs()]
            values = dict(zip(names, self.session.run(None, feed)))
            token = int(np.argmax(values[names[0]][0, -1]))
            if token in self.eos:
                break
            made.append(token)
            cache = {name: values[name.replace("past_key_values", "present")] for name in self.past}
            seen, step = total, [token]
            if any(mark in self.tokenizer.decode(made[-1:]) for mark in ("\n", '"')):
                break
        return self.tokenizer.decode(made, skip_special_tokens=True)


class LlamaGenerator:
    def __init__(self, path):
        from llama_cpp import Llama
        self.model = Llama(model_path=str(path), n_ctx=2048, n_threads=None, verbose=False, seed=0)

    def generate(self, prompt, limit=MAX_TOKENS, prefill=""):
        answer = self.model.create_chat_completion(
            messages=[{"role": "user", "content": prompt}], max_tokens=limit, temperature=0.0, top_k=1)
        return answer["choices"][0]["message"]["content"]


def shared_word(name, texts):
    """The name must say something the files have in common, not what one file says."""
    from organizer.analysis.content_names import words, content_word
    if len(texts) < 2:
        return True
    for word in words(name):
        if not content_word(word):
            continue
        found = sum(word.casefold() in text.casefold() for text in texts)
        if found >= 2:
            return True
    return False


class Polisher:
    def __init__(self, generator):
        self.generator = generator

    def __call__(self, phrase, texts):
        from organizer.analysis.content_names import tidy
        files = "\n".join(f"File {k + 1}: " + " ".join(t.split())[:300] for k, t in enumerate(texts[:6]))
        try:
            raw = self.generator.generate(PROMPT.format(files=files), prefill=PREFILL)
        except Exception:
            return ""
        first = raw.split('"')[0].splitlines()[0] if raw.strip() else ""
        first = re.sub(r"^(?:folder\s*name|폴더\s*이름)\s*[:：]\s*", "", first.strip(), flags=re.I)
        name = allowed(tidy(first), phrase, texts)
        return name if name and shared_word(name, texts) else ""


_polisher = None


def polisher():
    """A callable (phrase, texts) -> name, or None when no model is installed."""
    global _polisher
    if _polisher is None:
        ready, _ = status()
        if not ready:
            return None
        try:
            onnx = onnx_model()
            _polisher = Polisher(OnnxGenerator(*onnx) if onnx else LlamaGenerator(model_file()))
        except Exception:
            return None
    return _polisher
