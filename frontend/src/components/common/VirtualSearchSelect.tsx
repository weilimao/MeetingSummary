import { CheckOutlined, CloseCircleFilled, DownOutlined, LoadingOutlined } from "@ant-design/icons";
import { Input } from "antd";
import type { InputRef } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export interface VirtualSearchSelectOption {
  value: string;
  label?: string;
}

export interface VirtualSearchSelectProps {
  value: string;
  onChange: (value: string) => void;
  options: Array<string | VirtualSearchSelectOption>;
  placeholder?: string;
  loading?: boolean;
  disabled?: boolean;
  allowClear?: boolean;
  emptyText?: string;
  noMatchText?: string;
  itemHeight?: number;
  maxListHeight?: number;
  overscan?: number;
  ariaLabel?: string;
  className?: string;
}

interface NormalizedOption {
  value: string;
  label: string;
}

export function VirtualSearchSelect({
  value,
  onChange,
  options,
  placeholder = "输入或搜索选择",
  loading = false,
  disabled = false,
  allowClear = true,
  emptyText = "暂无可用选项，可直接输入",
  noMatchText = "未匹配到选项，将直接使用当前输入",
  itemHeight = 36,
  maxListHeight = 252,
  overscan = 4,
  ariaLabel,
  className = "",
}: VirtualSearchSelectProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<InputRef | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  const [open, setOpen] = useState(false);
  const [filterActive, setFilterActive] = useState(false);
  const [scrollTop, setScrollTop] = useState(0);
  const [activeIndex, setActiveIndex] = useState(-1);

  const normalizedOptions = useMemo<NormalizedOption[]>(() => {
    const seen = new Set<string>();
    const list: NormalizedOption[] = [];
    for (const item of options) {
      const val = typeof item === "string" ? item : item.value;
      const lbl = typeof item === "string" ? item : item.label || item.value;
      const trimmedVal = val.trim();
      if (!trimmedVal || seen.has(trimmedVal)) continue;
      seen.add(trimmedVal);
      list.push({ value: trimmedVal, label: lbl.trim() || trimmedVal });
    }
    return list;
  }, [options]);

  const trimmedQuery = filterActive ? value.trim().toLowerCase() : "";

  const filteredOptions = useMemo<NormalizedOption[]>(() => {
    if (!trimmedQuery) return normalizedOptions;
    return normalizedOptions.filter(
      (opt) =>
        opt.label.toLowerCase().includes(trimmedQuery) ||
        opt.value.toLowerCase().includes(trimmedQuery),
    );
  }, [normalizedOptions, trimmedQuery]);

  const scrollToIndex = useCallback(
    (index: number, center = false) => {
      if (index < 0 || !listRef.current) return;
      const targetTop = center
        ? Math.max(0, index * itemHeight - maxListHeight / 2 + itemHeight / 2)
        : index * itemHeight;
      const el = listRef.current;
      if (center) {
        el.scrollTop = targetTop;
        setScrollTop(targetTop);
        return;
      }
      const itemTop = index * itemHeight;
      const itemBottom = itemTop + itemHeight;
      if (itemTop < el.scrollTop) {
        el.scrollTop = itemTop;
        setScrollTop(itemTop);
      } else if (itemBottom > el.scrollTop + maxListHeight) {
        const nextTop = itemBottom - maxListHeight;
        el.scrollTop = nextTop;
        setScrollTop(nextTop);
      }
    },
    [itemHeight, maxListHeight],
  );

  const openDropdown = useCallback(
    (keepFilter: boolean) => {
      if (disabled) return;
      setFilterActive(keepFilter);
      setOpen(true);
      if (!keepFilter) {
        const selectedIdx = normalizedOptions.findIndex((opt) => opt.value === value);
        setActiveIndex(selectedIdx >= 0 ? selectedIdx : normalizedOptions.length > 0 ? 0 : -1);
      } else {
        setActiveIndex(0);
      }
    },
    [disabled, normalizedOptions, value],
  );

  const closeDropdown = useCallback(() => {
    setOpen(false);
    setFilterActive(false);
    setActiveIndex(-1);
  }, []);

  // Scroll to selected item when opening without an active search filter.
  useEffect(() => {
    if (!open || filterActive) return;
    const selectedIdx = filteredOptions.findIndex((opt) => opt.value === value);
    if (selectedIdx >= 0) {
      scrollToIndex(selectedIdx, true);
    } else {
      if (listRef.current) listRef.current.scrollTop = 0;
      setScrollTop(0);
    }
  }, [open, filterActive, filteredOptions, value, scrollToIndex]);

  // Reset scroll to top when active search query changes.
  useEffect(() => {
    if (!open || !filterActive) return;
    if (listRef.current) listRef.current.scrollTop = 0;
    setScrollTop(0);
    setActiveIndex(filteredOptions.length > 0 ? 0 : -1);
  }, [open, filterActive, trimmedQuery, filteredOptions.length]);

  useEffect(() => {
    if (!open) return;
    const handleOutsideMouseDown = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        closeDropdown();
      }
    };
    document.addEventListener("mousedown", handleOutsideMouseDown);
    return () => {
      document.removeEventListener("mousedown", handleOutsideMouseDown);
    };
  }, [open, closeDropdown]);

  const handleSelectOption = (nextVal: string) => {
    onChange(nextVal);
    closeDropdown();
  };

  const handleInputChange = (nextVal: string) => {
    onChange(nextVal);
    if (!disabled) {
      setFilterActive(true);
      setOpen(true);
    }
  };

  const handleClear = () => {
    onChange("");
    if (!disabled) {
      setFilterActive(true);
      setOpen(true);
      setScrollTop(0);
      if (listRef.current) listRef.current.scrollTop = 0;
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (disabled) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) {
        openDropdown(false);
        return;
      }
      if (filteredOptions.length === 0) return;
      const nextIdx = Math.min(filteredOptions.length - 1, Math.max(0, activeIndex + 1));
      setActiveIndex(nextIdx);
      scrollToIndex(nextIdx);
      return;
    }
    if (e.key === "ArrowUp") {
      if (!open || filteredOptions.length === 0) return;
      e.preventDefault();
      const prevIdx = Math.max(0, (activeIndex < 0 ? 0 : activeIndex) - 1);
      setActiveIndex(prevIdx);
      scrollToIndex(prevIdx);
      return;
    }
    if (e.key === "Enter") {
      if (open && activeIndex >= 0 && activeIndex < filteredOptions.length) {
        e.preventDefault();
        handleSelectOption(filteredOptions[activeIndex].value);
      }
      return;
    }
    if (e.key === "Escape" && open) {
      e.preventDefault();
      closeDropdown();
    }
  };

  const totalCount = filteredOptions.length;
  const totalHeight = totalCount * itemHeight;
  const visibleCount = Math.max(1, Math.ceil(maxListHeight / itemHeight));
  const maxScrollTop = Math.max(0, totalHeight - maxListHeight);
  const clampedScrollTop = Math.min(scrollTop, maxScrollTop);
  const startIndex = Math.max(0, Math.floor(clampedScrollTop / itemHeight) - overscan);
  const endIndex = Math.min(
    totalCount,
    Math.ceil(clampedScrollTop / itemHeight) + visibleCount + overscan,
  );
  const visibleItems = filteredOptions.slice(startIndex, endIndex);
  const offsetY = startIndex * itemHeight;

  return (
    <div ref={containerRef} className={`virtual-select ${className}`.trim()}>
      <Input
        ref={inputRef}
        value={value}
        disabled={disabled}
        placeholder={placeholder}
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-autocomplete="list"
        role="combobox"
        onFocus={() => {
          if (!open) openDropdown(false);
        }}
        onClick={() => {
          if (!open) openDropdown(false);
        }}
        onChange={(e) => handleInputChange(e.target.value)}
        onKeyDown={handleKeyDown}
        suffix={
          <span className="virtual-select-suffix">
            {allowClear && value && !disabled && (
              <button
                type="button"
                className="virtual-select-icon-btn"
                aria-label="清空输入"
                tabIndex={-1}
                onMouseDown={(e) => e.preventDefault()}
                onClick={handleClear}
              >
                <CloseCircleFilled />
              </button>
            )}
            <button
              type="button"
              className={`virtual-select-icon-btn virtual-select-arrow${open ? " is-open" : ""}`}
              aria-label={open ? "收起下拉列表" : "展开下拉列表"}
              tabIndex={-1}
              disabled={disabled}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                if (open) {
                  closeDropdown();
                } else {
                  openDropdown(false);
                  inputRef.current?.focus();
                }
              }}
            >
              {loading ? <LoadingOutlined spin /> : <DownOutlined />}
            </button>
          </span>
        }
      />

      {open && (
        <div className="virtual-select-dropdown">
          {normalizedOptions.length > 0 && (
            <div className="virtual-select-meta">
              {trimmedQuery
                ? `匹配 ${filteredOptions.length} / ${normalizedOptions.length} 个模型`
                : `共 ${normalizedOptions.length} 个模型 · 可输入过滤或直接自定义`}
            </div>
          )}

          {loading && normalizedOptions.length === 0 ? (
            <div className="virtual-select-empty">正在获取模型列表...</div>
          ) : normalizedOptions.length === 0 ? (
            <div className="virtual-select-empty">{emptyText}</div>
          ) : filteredOptions.length === 0 ? (
            <div className="virtual-select-empty">
              <div>{noMatchText}</div>
              {value.trim() && (
                <button
                  type="button"
                  className="virtual-select-custom-btn"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={closeDropdown}
                >
                  使用自定义模型：{value.trim()}
                </button>
              )}
            </div>
          ) : (
            <div
              ref={listRef}
              className="virtual-select-list"
              role="listbox"
              style={{ maxHeight: maxListHeight }}
              onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
            >
              <div className="virtual-select-spacer" style={{ height: totalHeight }}>
                <div
                  className="virtual-select-slice"
                  style={{ transform: `translateY(${offsetY}px)` }}
                >
                  {visibleItems.map((opt, idx) => {
                    const absoluteIndex = startIndex + idx;
                    const isSelected = opt.value === value;
                    const isActive = absoluteIndex === activeIndex;
                    return (
                      <div
                        key={opt.value}
                        role="option"
                        aria-selected={isSelected}
                        data-virtual-index={absoluteIndex}
                        style={{ height: itemHeight }}
                        className={`virtual-select-option${isSelected ? " is-selected" : ""}${
                          isActive ? " is-active" : ""
                        }`}
                        onMouseDown={(e) => e.preventDefault()}
                        onMouseEnter={() => setActiveIndex(absoluteIndex)}
                        onClick={() => handleSelectOption(opt.value)}
                      >
                        <span className="virtual-select-option-label" title={opt.label}>
                          {opt.label}
                        </span>
                        {isSelected && <CheckOutlined className="virtual-select-check" />}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
