import { useLayoutEffect, useRef, useState } from "react";
import { DESKTOP_QUERY } from "../config/appConfig.js";
import { useMediaQuery } from "../hooks/useBrowserEffects.js";
import { Sheet } from "./Sheets.jsx";
import { Icon } from "./ui.jsx";

function Preview({ card, onSelect }) {
  const [prompt, ...details] = card.preview.trim().split(/\n+/);
  return (
    <section className="cue-preview" aria-label="Cue card preview">
      <span className="cue-caption"><Icon name="card" size={17} />Preview</span>
      <h3>{prompt}</h3>
      {details.map((line, index) => <p key={index}>{line.replace(/^- /, "• ")}</p>)}
      <button type="button" className="btn main" data-dismiss onClick={() => onSelect(card.label)}>
        Choose this card <Icon name="arrow" size={18} />
      </button>
    </section>
  );
}

export function TopicBrowser({ options, selected, interview, showPreview, title, onSelect, onClose }) {
  const wide = useMediaQuery(DESKTOP_QUERY);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [peek, setPeek] = useState("");
  const list = useRef(null);
  const expandedRow = useRef(null);
  const search = useRef(null);
  const categories = [...new Set(options.map(item => item.category).filter(Boolean))];
  const keyword = query.trim().toLowerCase();
  const matches = options.filter(item => (!category || item.category === category)
    && item.label.toLowerCase().includes(keyword));
  const unit = interview ? "topic" : "cue card";
  const active = matches.find(item => item.label === selected);
  const ordered = active ? [active, ...matches.filter(item => item !== active)] : matches;
  // Browsing a card never commits a new selection or reveals a mock prompt.
  const preview = showPreview && (ordered.find(item => item.label === peek && item.preview)
    || (wide && ordered.find(item => item.preview)));

  useLayoutEffect(() => {
    list.current.scrollTop = 0;
  }, [query, category]);

  useLayoutEffect(() => {
    if (wide || !peek || !expandedRow.current) return;
    // Scroll only the results. Keep the filter bar and the underlying page still.
    const row = expandedRow.current.getBoundingClientRect();
    const viewport = list.current.getBoundingClientRect();
    if (row.top < viewport.top || row.bottom > viewport.bottom) {
      list.current.scrollTop += row.top - viewport.top;
    }
  }, [peek, wide]);

  function clearFilters() {
    setQuery("");
    setCategory("");
    setPeek("");
    search.current.focus();
  }

  return (
    <Sheet title={title} onClose={onClose} testId="topic-browser">
      <div className="browser-tools">
        <label className="library-search">
          <Icon name="search" size={18} />
          <input ref={search} type="search" aria-label="Search" placeholder={`Search ${unit}s`}
            value={query} onChange={event => { setQuery(event.target.value); setPeek(""); }} />
        </label>
        {categories.length > 0 && (
          <select aria-label="Category" value={category} onChange={event => { setCategory(event.target.value); setPeek(""); }}>
            <option value="">Category</option>
            {categories.map(name => <option key={name}>{name}</option>)}
          </select>
        )}
      </div>
      <div className="browser-summary">
        <span role="status">{matches.length} {unit}{matches.length === 1 ? "" : "s"}
          {category && <span className="filtered-category"> · {category}</span>}
        </span>
        {(keyword || category) && <button type="button" onClick={clearFilters}>Clear filters</button>}
      </div>
      <div className={`library${wide && showPreview ? " can-preview" : ""}${wide && preview ? " with-preview" : ""}`}>
        <div className="library-list" ref={list}>
          {!keyword && !category && (
            <button type="button" className="library-pick" data-dismiss aria-pressed={!selected} onClick={() => onSelect("")}>
              <Icon name="spark" size={19} />Any {unit}{!selected && <Icon name="check" size={18} />}
            </button>
          )}
          {ordered.map(item => {
            const open = item === preview;
            return (
              <div className="library-row" key={item.label} ref={open ? expandedRow : null}>
                <button type="button" className="library-pick" data-dismiss aria-pressed={item === active} onClick={() => onSelect(item.label)}>
                  <span>{item.label}</span>{item === active && <Icon name="check" size={18} />}
                </button>
                {showPreview && item.preview && (
                  <button type="button" className="library-peek" aria-label={`Preview ${item.label}`}
                    aria-expanded={open} onClick={() => setPeek(open && !wide ? "" : item.label)}>
                    {open && !wide ? "Hide" : "Preview"}<Icon name="chevron" size={14} />
                  </button>
                )}
                {!wide && open && <Preview card={item} onSelect={onSelect} />}
              </div>
            );
          })}
          {!matches.length && <p className="library-empty">No matches. Try another keyword or category.</p>}
        </div>
        {wide && preview && <Preview key={preview.label} card={preview} onSelect={onSelect} />}
      </div>
    </Sheet>
  );
}
