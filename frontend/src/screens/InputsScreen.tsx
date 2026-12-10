import { useRef, useState } from "react";
import { FileUp, Play } from "lucide-react";
import {
  Alert,
  AlertDescription,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DataTable,
} from "@/components/ui";
import { StatusChip } from "@/components/StatusChip";
import { ErrorState } from "@/components/StateViews";
import {
  STATIC_SAMPLE_BONDS,
  STATIC_SAMPLE_CALENDARS,
  STATIC_SAMPLE_MARKET,
} from "@/mocks/staticData";
import { errorCategoryNote } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ApiError, LoadSessionResponse, ParseFailure } from "@/types/bondforge";

export function FileDropZone({
  label,
  required,
  accept,
  fileName,
  statusText,
  onFileText,
}: {
  label: string;
  required?: boolean;
  accept: string;
  fileName: string | null;
  statusText: string | null;
  onFileText: (name: string, text: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  const readFile = (f: File) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        onFileText(f.name, reader.result);
      }
    };
    reader.readAsText(f);
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        const f = e.dataTransfer.files?.[0];
        if (f) readFile(f);
      }}
      onClick={() => inputRef.current?.click()}
      className={cn(
        "border border-dashed rounded-md p-4 cursor-pointer transition-colors bg-surface shadow-sm hover:bg-[var(--surface-alt)]",
        dragOver && "border-accent bg-[var(--accent-tint)]"
      )}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) readFile(f);
        }}
      />
      <div className="text-xs font-semibold flex items-center gap-1.5">
        <FileUp className="h-3.5 w-3.5 text-muted" />
        <span className="font-mono">{label}</span>
        {required && <span className="text-[10px] text-muted">(required)</span>}
      </div>
      <div className="text-[11px] text-muted mt-1">
        {fileName ? <span className="font-mono text-text">{fileName}</span> : "Drop file or click"}
      </div>
      {statusText && <div className="text-[11px] font-mono text-muted mt-1">{statusText}</div>}
    </div>
  );
}

export function LoadSampleButton({
  loading,
  onClick,
}: {
  loading?: boolean;
  onClick: () => void;
}) {
  return (
    <Button variant="primary" onClick={onClick} disabled={loading}>
      <Play className="h-3.5 w-3.5" />
      <span>{loading ? "Loading sample data..." : "Load sample data"}</span>
    </Button>
  );
}

export function ParseErrorList({ failures }: { failures: ParseFailure[] }) {
  if (failures.length === 0) return null;
  return (
    <Card>
      <CardHeader className="py-2 flex-row items-center justify-between space-y-0">
        <CardTitle>Row Parse / Compile / Resolve Rejections ({failures.length})</CardTitle>
        <Badge variant="secondary">Per-row errors never halt valid bonds</Badge>
      </CardHeader>
      <CardContent className="p-3">
        <DataTable
          rows={failures}
          rowKey={(f, idx) => `${f.index}-${idx}`}
          columns={[
            {
              key: "index",
              header: "Row #",
              render: (f) => <span className="font-mono">{f.index + 1}</span>,
            },
            {
              key: "bond_id",
              header: "Bond ID",
              render: (f) => <span className="font-mono font-medium">{f.bond_id ?? "(null)"}</span>,
            },
            {
              key: "status",
              header: "Status",
              render: (f) => (
                <StatusChip status={f.error_type === "MaturedError" ? "MATURED" : "ERROR"} />
              ),
            },
            {
              key: "error_type",
              header: "Error Type",
              render: (f) => (
                <span className="font-mono" style={{ color: "var(--bad)" }}>
                  {f.error_type}{" "}
                  <span className="text-[10px] text-muted">
                    ({errorCategoryNote(f.error_type).category})
                  </span>
                </span>
              ),
            },
            {
              key: "field",
              header: "Field",
              render: (f) => <span className="font-mono text-muted">{f.field ?? "n/a"}</span>,
            },
            { key: "message", header: "Message" },
          ]}
        />
      </CardContent>
    </Card>
  );
}

export function InputsScreen({
  apiConnected,
  sessionInfo,
  loading,
  error,
  onLoadSample,
  onLoadCustom,
  onGoPortfolio,
}: {
  apiConnected: boolean;
  sessionInfo: LoadSessionResponse | null;
  loading: boolean;
  error: ApiError | Error | null;
  onLoadSample: () => void;
  onLoadCustom: (payload: {
    bondsText: string;
    calendarsText: string;
    marketText: string;
    demandCsv?: string | null;
  }) => void;
  onGoPortfolio: () => void;
}) {
  const [bondsText, setBondsText] = useState<string | null>(null);
  const [bondsName, setBondsName] = useState<string | null>(null);
  const [calsText, setCalsText] = useState<string | null>(null);
  const [calsName, setCalsName] = useState<string | null>(null);
  const [marketText, setMarketText] = useState<string | null>(null);
  const [marketName, setMarketName] = useState<string | null>(null);
  const [demandText, setDemandText] = useState<string | null>(null);
  const [demandName, setDemandName] = useState<string | null>(null);
  const [localParseErr, setLocalParseErr] = useState<string | null>(null);

  const handleUploadSubmit = () => {
    setLocalParseErr(null);
    if (!bondsText || !calsText || !marketText) {
      setLocalParseErr("Provide bonds.json, calendars.json, and market.json.");
      return;
    }
    onLoadCustom({
      bondsText,
      calendarsText: calsText,
      marketText,
      demandCsv: demandText,
    });
  };

  const loadEdgePreset = (kind: "empty" | "all-invalid") => {
    setLocalParseErr(null);
    const bonds =
      kind === "empty"
        ? { schema_version: 1, bonds: [] }
        : {
            schema_version: 1,
            bonds: STATIC_SAMPLE_BONDS.bonds.filter((b) =>
              ["X-FLOATING", "X-COUPON-UNIT", "X-DAYCOUNT", "X-OFF-GRID-STUB"].includes(
                b.bond_id
              )
            ),
          };
    onLoadCustom({
      bondsText: JSON.stringify(bonds),
      calendarsText: JSON.stringify(STATIC_SAMPLE_CALENDARS),
      marketText: JSON.stringify(STATIC_SAMPLE_MARKET),
      demandCsv: null,
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold tracking-tight">Inputs &amp; Session Compilation</h1>
          <p className="text-xs text-muted mt-0.5">
            Upload portfolio, calendars, market snapshot, and optional demand CSV — or load the 25-bond sample portfolio.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <LoadSampleButton loading={loading} onClick={onLoadSample} />
          {sessionInfo && (
            <Button variant="secondary" onClick={onGoPortfolio}>
              Open Portfolio Table
            </Button>
          )}
        </div>
      </div>

      {!apiConnected && (
        <Alert variant="warn">
          <AlertDescription className="mt-0 text-text">
            API server is offline — viewing static <span className="font-mono">results/</span> mock data.
            Start the API wrapper (<span className="font-mono">.venv/bin/python -m api</span>) to compile custom uploads live.
          </AlertDescription>
        </Alert>
      )}

      {localParseErr && <ErrorState error={localParseErr} />}
      {error && <ErrorState error={error} />}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <FileDropZone
          label="bonds.json"
          required
          accept=".json,application/json"
          fileName={bondsName}
          statusText={bondsText ? `${bondsText.length.toLocaleString()} bytes` : null}
          onFileText={(name, txt) => {
            setBondsName(name);
            setBondsText(txt);
          }}
        />
        <FileDropZone
          label="calendars.json"
          required
          accept=".json,application/json"
          fileName={calsName}
          statusText={calsText ? `${calsText.length.toLocaleString()} bytes` : null}
          onFileText={(name, txt) => {
            setCalsName(name);
            setCalsText(txt);
          }}
        />
        <FileDropZone
          label="market.json"
          required
          accept=".json,application/json"
          fileName={marketName}
          statusText={marketText ? `${marketText.length.toLocaleString()} bytes` : null}
          onFileText={(name, txt) => {
            setMarketName(name);
            setMarketText(txt);
          }}
        />
        <FileDropZone
          label="demand.csv"
          accept=".csv,text/csv"
          fileName={demandName}
          statusText={demandText ? `${demandText.length.toLocaleString()} bytes` : "Optional"}
          onFileText={(name, txt) => {
            setDemandName(name);
            setDemandText(txt);
          }}
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            disabled={!apiConnected || loading || !bondsText || !calsText || !marketText}
            onClick={handleUploadSubmit}
          >
            Compile &amp; Load Uploaded Files
          </Button>
          <span className="text-[11px] text-muted">
            Upload limit: 64 MB (100k bonds ≈ 4 GB server RSS)
          </span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[11px] text-muted">Edge tests:</span>
          <Button
            size="sm"
            variant="secondary"
            disabled={!apiConnected || loading}
            onClick={() => loadEdgePreset("empty")}
          >
            Empty bonds: []
          </Button>
          <Button
            size="sm"
            variant="secondary"
            disabled={!apiConnected || loading}
            onClick={() => loadEdgePreset("all-invalid")}
          >
            All-invalid (4 rows)
          </Button>
        </div>
      </div>

      {sessionInfo && (
        <Card>
          <CardHeader className="py-2">
            <CardTitle>Compiled Session Summary</CardTitle>
          </CardHeader>
          <CardContent className="p-3">
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3 text-xs">
              <div>
                <div className="text-muted">Bonds input</div>
                <div className="font-mono font-semibold text-sm">{sessionInfo.counts.bonds_input}</div>
              </div>
              <div>
                <div className="text-muted">Compiled OK</div>
                <div className="font-mono font-semibold text-sm">{sessionInfo.counts.bonds_compiled}</div>
              </div>
              <div>
                <div className="text-muted">Resolved OK</div>
                <div className="font-mono font-semibold text-sm" style={{ color: "var(--ok)" }}>
                  {sessionInfo.counts.bonds_resolved}
                </div>
              </div>
              <div>
                <div className="text-muted">Rejected rows</div>
                <div className="font-mono font-semibold text-sm" style={{ color: "var(--bad)" }}>
                  {sessionInfo.parse_failures.length}
                </div>
              </div>
              <div>
                <div className="text-muted">Curves / Calendars</div>
                <div className="font-mono font-semibold text-sm">
                  {sessionInfo.counts.curves} / {sessionInfo.counts.calendars}
                </div>
              </div>
              <div>
                <div className="text-muted">Demand rows</div>
                <div className="font-mono font-semibold text-sm">
                  {sessionInfo.counts.demand_rows ?? "none"}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {sessionInfo && <ParseErrorList failures={sessionInfo.parse_failures} />}
    </div>
  );
}
