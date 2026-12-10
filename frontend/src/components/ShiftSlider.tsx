import { useEffect, useState } from "react";
import { Button, Input, RadixSlider } from "@/components/ui";

const PRESET_SHIFTS = [-200, -100, -25, 0, 25, 100, 200];

export function ShiftSlider({
  value,
  onChange,
  min = -500,
  max = 500,
  step = 5,
}: {
  value: number;
  onChange: (bp: number) => void;
  min?: number;
  max?: number;
  step?: number;
}) {
  const [textVal, setTextVal] = useState(String(value));
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setTextVal(String(value));
    setError(null);
  }, [value]);

  const handleManualSubmit = (raw: string) => {
    setTextVal(raw);
    const trimmed = raw.trim();
    if (!trimmed) {
      setError("Enter an integer shift in bp");
      return;
    }
    const n = Number(trimmed);
    if (!Number.isInteger(n)) {
      setError("shift_bp must be an integer");
      return;
    }
    if (n < -10000 || n > 10000) {
      setError("shift_bp beyond ±10,000 bp is rejected by the engine");
      return;
    }
    setError(null);
    onChange(n);
  };

  const clampedForSlider = Math.max(min, Math.min(max, value));

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xs font-medium text-muted">Parallel shift (bp)</span>
        <div className="w-48">
          <RadixSlider
            value={[clampedForSlider]}
            min={min}
            max={max}
            step={step}
            onValueChange={([v]) => onChange(v)}
          />
        </div>
        <div className="flex items-center gap-1">
          <Input
            type="text"
            value={textVal}
            onChange={(e) => handleManualSubmit(e.target.value)}
            className="w-20 font-mono text-right"
            aria-label="Parallel shift basis points"
          />
          <span className="text-xs font-mono text-muted">bp</span>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {PRESET_SHIFTS.map((bp) => (
            <Button
              key={bp}
              size="sm"
              variant={value === bp ? "primary" : "secondary"}
              onClick={() => onChange(bp)}
              className="font-mono h-6 px-2 text-[11px]"
            >
              {bp > 0 ? `+${bp}` : bp}
            </Button>
          ))}
        </div>
      </div>
      {error && (
        <div className="text-xs font-mono" style={{ color: "var(--bad)" }}>
          ValidationError: {error}
        </div>
      )}
    </div>
  );
}
