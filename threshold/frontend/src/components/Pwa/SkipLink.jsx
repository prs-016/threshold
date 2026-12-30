export const MAIN_CONTENT_ID = "main-content";

/** First focusable element on every page: jumps keyboard users past the navbar. */
export default function SkipLink({ targetId = MAIN_CONTENT_ID }) {
  const onClick = (event) => {
    const target = document.getElementById(targetId);
    if (!target) return;
    event.preventDefault();
    target.focus();
    target.scrollIntoView?.({ block: "start" });
  };
  return (
    <a
      href={`#${targetId}`}
      onClick={onClick}
      className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-[100] focus:rounded-lg focus:bg-teal-light focus:px-4 focus:py-2 focus:text-sm focus:font-bold focus:text-navy"
    >
      Skip to content
    </a>
  );
}
