"""Offline, extractive report drafting with a constrained causal language model."""

from pathlib import Path

from .workflow import Provider


class LocalReport(Provider):
    model = "HuggingFaceTB/SmolLM2-135M-Instruct@12fd25f77366fa6b3b4b768ec3050bf629380bac"

    def __init__(self):
        from transformers import AutoModelForCausalLM, AutoTokenizer

        directory = Path(__file__).resolve().parents[1] / ".local-services/smollm"
        args = {"local_files_only": True, "trust_remote_code": False}
        self.tokenizer = AutoTokenizer.from_pretrained(str(directory), **args)
        self.lm = AutoModelForCausalLM.from_pretrained(
            str(directory), use_safetensors=True, **args
        ).eval()
        self.labels = {
            letter: self.tokenizer.encode(letter, add_special_tokens=False)[0]
            for letter in "ABCDEFGHIJKL"
        }
        if len(set(self.labels.values())) != len(self.labels):
            raise ValueError("distinct labels required")

    def prompt(self, draft):
        candidates = dict(zip(self.labels, draft["summary"][1:13]))
        lines = "\n".join(k + " " + text for k, text in candidates.items())
        prompt = (
            "Arrange a financial dispute review. Prioritize unresolved issues, conflicting claims "
            "and material ledger amounts. Select the most important lines first by letter.\n"
            + draft["summary"][0]
            + "\n"
            + lines
            + "\nOrder "
        )
        return self.tokenizer.encode(prompt, add_special_tokens=False), candidates

    def estimate(self, proposal):
        ids, candidates = self.prompt(proposal)
        return len(ids) + min(4, len(candidates))

    def report(self, proposal, stop):
        import torch

        ids, candidates = self.prompt(proposal)
        chosen = []
        # Greedy decoding over the remaining sentence IDs, with no free-form output channel.
        cache = None
        with torch.inference_mode():
            for _ in range(min(4, len(candidates))):
                if stop.is_set():
                    raise TimeoutError
                out = self.lm(input_ids=torch.tensor([ids]), cache=cache, use_cache=True)
                cache = out.cache
                scores = out.logits[0, -1]
                winner = max(candidates, key=lambda k: float(scores[self.labels[k]]))
                ids = [self.labels[winner]]
                chosen.append(candidates.pop(winner))
        summary = proposal["summary"]
        proposal["summary"] = [summary[0], *chosen, *candidates.values(), *summary[13:]]
        proposal["emphasis"] = (
            "payments" if chosen and chosen[0].startswith("Ledger") else "evidence"
        )
        return proposal
