import { ToggleGroup, ToggleGroupItem } from "@/components/ui";
import type { Engine } from "@/types/bondforge";

const ENGINES: { value: Engine; label: string; note: string }[] = [
  { value: "float64_scalar", label: "Scalar", note: "float64" },
  { value: "float64_batch", label: "Batch", note: "NumPy packed" },
  { value: "decimal50_reference", label: "Reference", note: "Decimal(50)" },
];

export function EngineToggle({
  value,
  onChange,
  disabled,
}: {
  value: Engine;
  onChange: (e: Engine) => void;
  disabled?: boolean;
}) {
  return (
    <ToggleGroup
      type="single"
      value={value}
      onValueChange={(v) => {
        if (v) onChange(v as Engine);
      }}
      disabled={disabled}
      aria-label="Pricing engine"
    >
      {ENGINES.map((eng) => (
        <ToggleGroupItem key={eng.value} value={eng.value}>
          <span>{eng.label}</span>
          <span className="font-mono text-[10px] text-muted">{eng.note}</span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
