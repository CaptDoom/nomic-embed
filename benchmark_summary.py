"""Manual local comparison using synthetic text only; does not touch the database."""
import time
import ai_summary

if __name__ == "__main__":
    body = ("All sections must submit the names of two nominees to the Training Office by 25 September 2026. "
            "Training will take place in the main hall on 28 September 2026 at 0900. No payment is required.")
    for model in ("gemma3:1b", "llama3.2"):
        ai_summary.SUMMARY_MODEL = model
        started = time.perf_counter()
        result = ai_summary.generate_ai_summary(body, "Training attendance", "TRG/42", "22 September 2026")
        print(model, "seconds:", round(time.perf_counter() - started, 2), flush=True)
        print(result, flush=True)
