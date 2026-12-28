import { useEffect, useState } from "react";

export interface Notice {
  text: string;
  isError: boolean;
}

export function Toast({ notice }: { notice: Notice | null }) {
  const [shown, setShown] = useState(false);

  useEffect(() => {
    if (!notice) return;
    setShown(true);
    const timer = setTimeout(() => setShown(false), 3500);
    return () => clearTimeout(timer);
  }, [notice]);

  return (
    <div className={`toast${notice?.isError ? " error" : ""}${shown ? " show" : ""}`} role="status" aria-live="polite">
      {notice?.text}
    </div>
  );
}
