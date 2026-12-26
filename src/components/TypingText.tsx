import React, { useEffect, useRef, useState } from "react";

/**
 * Professional typewriter reveal for new Kodra answers.
 *
 * - Characters appear smoothly (requestAnimationFrame), in small chunks
 *   whose size adapts to the answer length so short replies feel snappy
 *   and long ones never drag: total reveal is clamped to ~0.6–6.5s.
 * - A blinking cursor sits at the reveal point.
 * - Click / tap (or Enter / Space when focused) skips to the full text.
 * - Restored history passes `animate={false}` and shows instantly.
 * - `prefers-reduced-motion` disables the animation entirely.
 * - Fenced code blocks render as code from the first character, even
 *   while the closing fence has not been revealed yet, so code stays
 *   readable throughout the reveal.
 */

interface TypingTextProps {
  text: string;
  /** Animate only for answers that arrive during this session. */
  animate?: boolean;
  className?: string;
  /** Called as the reveal grows (e.g. to keep the chat scrolled down). */
  onReveal?: () => void;
  /** Called when the reveal finishes or is skipped. */
  onDone?: () => void;
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Total reveal time: fast for short answers, capped for long ones. */
function revealDurationMs(length: number): number {
  return Math.min(6500, Math.max(600, 350 + length * 9));
}

const Cursor: React.FC = () => (
  <span
    aria-hidden="true"
    className="kodra-typing-cursor ml-0.5 inline-block h-[1em] w-[7px] translate-y-[2px] rounded-[1px] bg-cyan-300"
  />
);

/** Inline `code` and **bold** inside a prose segment. */
function renderInline(segment: string, keyPrefix: string): React.ReactNode[] {
  const parts = segment.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={`${keyPrefix}-${i}`}
          className="rounded bg-white/10 px-1 py-0.5 font-mono text-[0.85em] text-cyan-200"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={`${keyPrefix}-${i}`} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <React.Fragment key={`${keyPrefix}-${i}`}>{part}</React.Fragment>;
  });
}

/**
 * Render revealed text, splitting fenced code blocks out of the prose.
 * An unclosed fence (still being typed) is treated as a code block so
 * the layout does not jump when the closing fence arrives.
 */
function renderRichText(revealed: string, typing: boolean): React.ReactNode {
  const segments = revealed.split("```");
  const lastIndex = segments.length - 1;
  return segments.map((segment, i) => {
    const isCode = i % 2 === 1;
    const isLast = i === lastIndex;
    if (isCode) {
      // Drop the language tag on the fence line (```python).
      const code = segment.replace(/^[A-Za-z0-9_+-]*\n/, "");
      return (
        <pre
          key={i}
          className="my-3 overflow-x-auto rounded-xl border border-white/10 bg-black/40 p-3.5 font-mono text-[13px] leading-relaxed text-slate-200"
        >
          <code>
            {code}
            {isLast && typing && <Cursor />}
          </code>
        </pre>
      );
    }
    // Hide a partial fence / emphasis marker at the reveal edge.
    const prose = isLast && typing ? segment.replace(/(`{1,2}|\*{1,2})$/, "") : segment;
    if (!prose && !(isLast && typing)) return null;
    return (
      <span key={i} className="whitespace-pre-wrap break-words">
        {renderInline(prose, `p${i}`)}
        {isLast && typing && <Cursor />}
      </span>
    );
  });
}

export const TypingText: React.FC<TypingTextProps> = ({
  text,
  animate = false,
  className,
  onReveal,
  onDone,
}) => {
  const shouldAnimate = animate && text.length > 0 && !prefersReducedMotion();
  const [count, setCount] = useState(() => (shouldAnimate ? 0 : text.length));
  const [typing, setTyping] = useState(shouldAnimate);
  const rafRef = useRef<number | null>(null);
  const countRef = useRef(count);
  const prevTextRef = useRef("");
  const doneRef = useRef(!shouldAnimate);
  const onRevealRef = useRef(onReveal);
  onRevealRef.current = onReveal;
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  useEffect(() => {
    if (!animate || text.length === 0 || prefersReducedMotion() || doneRef.current) {
      // History, reduced motion, or a text change after the reveal
      // finished (e.g. a late job update): show it all at once.
      countRef.current = text.length;
      prevTextRef.current = text;
      setCount(text.length);
      setTyping(false);
      doneRef.current = true;
      if (animate) onDoneRef.current?.();
      return;
    }
    // If the text grew mid-reveal (streaming update), keep going from
    // where we are instead of restarting.
    const continuing = prevTextRef.current !== "" && text.startsWith(prevTextRef.current);
    const from = continuing ? Math.min(countRef.current, text.length) : 0;
    prevTextRef.current = text;
    countRef.current = from;
    setCount(from);
    setTyping(true);
    const duration = revealDurationMs(text.length - from);
    let start: number | null = null;
    const tick = (now: number) => {
      if (start === null) start = now;
      const progress = Math.min(1, (now - start) / duration);
      // Steady stream; long answers reveal several characters per frame.
      const next = Math.min(
        text.length,
        Math.max(from + 1, from + Math.floor(progress * (text.length - from))),
      );
      if (next !== countRef.current) {
        countRef.current = next;
        setCount(next);
        onRevealRef.current?.();
      }
      if (progress < 1) {
        rafRef.current = window.requestAnimationFrame(tick);
      } else {
        countRef.current = text.length;
        setCount(text.length);
        setTyping(false);
        doneRef.current = true;
        onRevealRef.current?.();
        onDoneRef.current?.();
      }
    };
    rafRef.current = window.requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    };
  }, [text, animate]);

  const skip = () => {
    if (!typing) return;
    if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current);
    rafRef.current = null;
    countRef.current = text.length;
    setCount(text.length);
    setTyping(false);
    doneRef.current = true;
    onRevealRef.current?.();
    onDoneRef.current?.();
  };

  const revealed = text.slice(0, count);

  return (
    <div
      className={`${className ?? ""} ${typing ? "cursor-pointer" : ""}`}
      onClick={typing ? skip : undefined}
      onKeyDown={
        typing
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                skip();
              }
            }
          : undefined
      }
      role={typing ? "button" : undefined}
      tabIndex={typing ? 0 : undefined}
      title={typing ? "Tap to show the full answer" : undefined}
      aria-label={typing ? "Kodra is typing. Activate to show the full answer." : undefined}
    >
      {/* Screen readers get the complete answer, not the stream. */}
      <span className="sr-only">{text}</span>
      <div aria-hidden="true">{renderRichText(revealed, typing)}</div>
    </div>
  );
};
