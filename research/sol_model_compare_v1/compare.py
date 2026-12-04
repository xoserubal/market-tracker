"""Comparación de dos modelos para Sol (análisis diario de mercado) sin tocar producción.

Para cada fecha construye UNA vez el system prompt y el mensaje de usuario con las mismas
funciones de `scripts/market_analysis_llm.py` y los envía, idénticos, a cada modelo.

- No escribe nada en docs/data/: las respuestas van a research/sol_model_compare_v1/out/.
- Pide a OpenRouter el coste real (`usage: {include: true}` → `usage.cost`; si no llega,
  `GET /api/v1/generation?id=`).
- Idempotente: si la salida de (fecha, modelo) ya existe, no vuelve a llamar.
- Guarda de gasto: si una llamada cuesta más de --max-call-cost (1 $ por defecto), para.

Corrección del payload frente a la recuperación de producción: `flow_state_lib.build_context()`
usa el historial de Flow COMPLETO (hasta la última captura), así que al recuperar el 2 y el 3 de
diciembre el 4-dic, la columna «Mecánico» se calculó con datos posteriores a la fecha. Aquí el
historial se recorta a filas con fecha <= la del informe (`--no-truncate` reproduce lo de
producción).

Uso:
    py -3 research/sol_model_compare_v1/compare.py --dry-run          # solo construye payloads
    py -3 research/sol_model_compare_v1/compare.py                    # llama (gasta crédito)
    py -3 research/sol_model_compare_v1/compare.py --dates 2026-12-02 --models openai/gpt-6.2-sol
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE / "out"
sys.path.insert(0, str(ROOT / "scripts"))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import market_analysis_llm as mal  # noqa: E402
import flow_state_lib as fsl  # noqa: E402
from paper_trading import compute_cost  # noqa: E402

DEFAULT_DATES = ["2026-12-02", "2026-12-03", "2026-12-04"]
DEFAULT_MODELS = ["openai/gpt-5.6-sol", "openai/gpt-6.2-sol"]
REASONING_EFFORT = "high"
MAX_TOKENS = 24000


def load_env_key() -> None:
    if os.environ.get("OPENROUTER_API_KEY"):
        return
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("OPENROUTER_API_KEY="):
            os.environ["OPENROUTER_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")
            return


def build_payload(date: str, truncate: bool) -> tuple[str, str, str | None]:
    orig = fsl.load_flow_history
    if truncate:
        def _truncated(root=fsl.ROOT):
            hist = orig(root)
            return {tk: [r for r in rows if (r.get("date") or "") <= date] for tk, rows in hist.items()}
        fsl.load_flow_history = _truncated
    try:
        system_prompt = mal.PROMPT_PATH.read_text(encoding="utf-8") + mal.OUTPUT_FORMAT_ADDENDUM
        user_message, prev = mal.build_user_message(date)
    finally:
        fsl.load_flow_history = orig
    return system_prompt, user_message, prev


def slug(model: str) -> str:
    return model.split("/")[-1]


def fetch_generation_cost(gen_id: str, api_key: str) -> float | None:
    for _ in range(6):
        try:
            req = urllib.request.Request(
                f"https://openrouter.ai/api/v1/generation?id={gen_id}",
                headers={"Authorization": f"Bearer {api_key}"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r).get("data") or {}
            if d.get("total_cost") is not None:
                return float(d["total_cost"])
        except Exception:
            pass
        time.sleep(5)
    return None


def call(model: str, system: str, user: str) -> dict:
    from openai import OpenAI
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY no definida")
    # Mismo cliente que paper_trading.call_model, con usage.include para el coste real.
    client = OpenAI(api_key=api_key, base_url="https://openrouter.ai/api/v1", timeout=600.0,
                    default_headers={"HTTP-Referer": "https://github.com/market-tracker",
                                     "X-Title": "AI Picks Lab"})
    t0 = time.monotonic()
    resp = client.chat.completions.create(
        model=model, max_tokens=MAX_TOKENS,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        extra_body={"reasoning": {"effort": REASONING_EFFORT}, "usage": {"include": True}},
    )
    latency_ms = (time.monotonic() - t0) * 1000
    msg = resp.choices[0].message
    text = msg.content or ""
    usage = resp.usage
    extra = getattr(usage, "model_extra", None) or {}
    cost = extra.get("cost")
    cost_source = "usage.cost"
    if cost is None:
        cost = fetch_generation_cost(resp.id, api_key)
        cost_source = "generation_endpoint" if cost is not None else "unavailable"
    details = getattr(usage, "completion_tokens_details", None)
    pdetails = getattr(usage, "prompt_tokens_details", None)
    return {
        "generation_id": resp.id, "provider": getattr(resp, "provider", None) or (resp.model_extra or {}).get("provider"),
        "returned_model": resp.model, "finish_reason": resp.choices[0].finish_reason,
        "raw": text, "input_tokens": usage.prompt_tokens, "output_tokens": usage.completion_tokens,
        "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
        "cached_input_tokens": getattr(pdetails, "cached_tokens", None) if pdetails else None,
        "cost_usd_real": float(cost) if cost is not None else None, "cost_source": cost_source,
        "cost_details": extra.get("cost_details"), "latency_ms": round(latency_ms),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", nargs="+", default=DEFAULT_DATES)
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-truncate", action="store_true")
    ap.add_argument("--max-call-cost", type=float, default=1.0)
    args = ap.parse_args()

    load_env_key()
    OUT.mkdir(parents=True, exist_ok=True)
    total = 0.0
    for date in args.dates:
        system, user, prev = build_payload(date, truncate=not args.no_truncate)
        sha = hashlib.sha256((system + "\n\x00\n" + user).encode("utf-8")).hexdigest()
        (OUT / f"{date}_user_message.md").write_text(user, encoding="utf-8")
        print(f"[{date}] payload: system {len(system)} chars, user {len(user)} chars, prev={prev}, sha256={sha[:12]}")
        for model in args.models:
            path = OUT / f"{date}_{slug(model)}.json"
            if path.exists():
                print(f"  {model}: ya existe {path.name}, no se vuelve a llamar")
                continue
            if args.dry_run:
                continue
            print(f"  {model}: llamando...", flush=True)
            try:
                r = call(model, system, user)
            except Exception as e:
                print(f"  {model}: ERROR {type(e).__name__}: {str(e)[:300]}")
                return 1
            structured = mal.extract_json_block(r["raw"])
            prose = re.sub(r"```json\s*\{[\s\S]*?\}\s*```", "", r["raw"]).strip()
            row = {
                "date": date, "prev_date": prev, "model": model, "reasoning_effort": REASONING_EFFORT,
                "max_tokens": MAX_TOKENS, "payload_sha256": sha, "flow_history_truncated": not args.no_truncate,
                **{k: v for k, v in r.items() if k != "raw"},
                "cost_usd_model_pricing": round(compute_cost(model, r["input_tokens"], r["output_tokens"]), 6),
                "prose": prose, "structured": structured, "structured_parse_ok": structured is not None,
                "raw": r["raw"],
            }
            path.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
            c = r["cost_usd_real"]
            total += c or 0
            print(f"  {model}: {r['input_tokens']} in / {r['output_tokens']} out "
                  f"(razonamiento {r['reasoning_tokens']}), {r['latency_ms']/1000:.0f}s, "
                  f"coste real {c} ({r['cost_source']}), MODEL_PRICING {row['cost_usd_model_pricing']}, "
                  f"finish={r['finish_reason']}, JSON {'OK' if structured else 'FALLO'}")
            if c is None or c > args.max_call_cost:
                print(f"PARADA: coste de la llamada {c} fuera de lo previsto (> {args.max_call_cost} $ o desconocido).")
                return 2
    print(f"Coste real total de esta ejecución: {total:.4f} $")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
