import { AlertCircle, Inbox } from "lucide-react";
import type { ApiError } from "@/types/bondforge";
import { errorCategoryNote } from "@/lib/format";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Card,
  CardContent,
  Skeleton,
} from "@/components/ui";

export function LoadingSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <Card>
      <CardContent className="p-4 space-y-2.5">
        {Array.from({ length: rows }).map((_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </CardContent>
    </Card>
  );
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <Card>
      <CardContent className="p-8 flex flex-col items-center justify-center text-center gap-2">
        <Inbox className="h-6 w-6 text-muted" />
        <div className="text-sm font-medium text-text">{title}</div>
        <div className="text-xs text-muted max-w-md">{description}</div>
        {actionLabel && onAction && (
          <Button variant="primary" size="sm" onClick={onAction} className="mt-2">
            {actionLabel}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

export function ErrorState({
  error,
  onRetry,
}: {
  error: ApiError | Error | string;
  onRetry?: () => void;
}) {
  const isApi =
    typeof error === "object" && error !== null && "error_type" in error;
  const title = isApi ? (error as ApiError).error_type : "Request Error";
  const message = isApi
    ? (error as ApiError).message
    : typeof error === "string"
      ? error
      : error.message;
  const field = isApi ? (error as ApiError).field : null;
  const bondId = isApi ? (error as ApiError).bond_id : null;
  const note = isApi ? errorCategoryNote((error as ApiError).error_type) : null;

  return (
    <Alert variant="bad">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-start gap-2.5 min-w-0">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" style={{ color: "var(--bad)" }} />
          <div className="space-y-1 min-w-0">
            <AlertTitle className="flex flex-wrap items-center gap-2">
              <Badge variant="bad">{title}</Badge>
              {note && (
                <span className="text-[11px] font-normal text-muted">
                  ({note.category} — {note.guidance})
                </span>
              )}
            </AlertTitle>
            <AlertDescription className="text-text break-words">
              {message}
            </AlertDescription>
            {(field || bondId) && (
              <div className="flex gap-3 font-mono text-[11px] text-muted pt-0.5">
                {bondId && <span>bond_id: {bondId}</span>}
                {field && <span>field: {field}</span>}
              </div>
            )}
          </div>
        </div>
        {onRetry && (
          <Button size="sm" variant="secondary" onClick={onRetry}>
            Retry
          </Button>
        )}
      </div>
    </Alert>
  );
}
