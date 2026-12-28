// Sandbox entrypoint: validate the bind receipt, then copy it to /output
// exactly as required. Failing loudly here beats writing a receipt the
// scorer would reject as invalid.
import { copyFileSync, mkdirSync, readFileSync } from "node:fs";

const raw = readFileSync("/bot/PREDICTED.json", "utf8");
const bind = JSON.parse(raw);
if (!bind.handle || !bind.order || !bind.receipt?.signature) {
  throw new Error("PREDICTED.json missing handle, order, or receipt.signature");
}
if (Buffer.byteLength(raw, "utf8") > 16384) {
  throw new Error("PREDICTED.json exceeds the 16,384 byte bind_file cap");
}

mkdirSync("/output", { recursive: true });
copyFileSync("/bot/PREDICTED.json", "/output/PREDICTED.json");
