import { ArrowRight } from 'lucide-react';
import type { SiteState } from '../../api/types';
import { useLocale } from '../../i18n/locale';

export interface StockBarEntry {
  site: string;
  units: number;
  variant: 'site-a' | 'site-b' | 'other';
}

interface StockComparisonBarProps {
  label: string;
  totalReceived: number;
  sites: SiteState[];
  reservedBySite: Map<string, number>;
  available: number;
  inTransit: number;
  delivered: number;
  projected?: boolean;
  showFlow?: boolean;
}

export function StockComparisonBar({
  label,
  totalReceived,
  sites,
  reservedBySite,
  available,
  inTransit,
  delivered,
  projected = false,
  showFlow = false,
}: StockComparisonBarProps) {
  const { t } = useLocale();

  const sortedSites = sites.slice().sort((a, b) => a.site.localeCompare(b.site));
  const primaryA = sortedSites[0];
  const primaryB = sortedSites[1];
  const extraSites = sortedSites.slice(2);

  const aUnits = primaryA ? (reservedBySite.get(primaryA.site) ?? 0) : 0;
  const bUnits = primaryB ? (reservedBySite.get(primaryB.site) ?? 0) : 0;
  const otherUnits = extraSites.reduce(
    (sum, s) => sum + (reservedBySite.get(s.site) ?? 0),
    0,
  );

  const pct = (units: number) =>
    totalReceived > 0 ? `${Math.max(0, (units / totalReceived) * 100)}%` : '0%';

  return (
    <div className={projected ? 'v1-bar-region v1-bar-region--projected' : 'v1-bar-region'}>
      <p className="v1-bar-region-label">{label}</p>
      {showFlow && (
        <ol className="stock-flow" aria-label={t('stock.flow')}>
          {([
            ['coord.received', totalReceived],
            ['coord.available', available],
            ['coord.reserved', aUnits + bUnits + otherUnits],
            ['coord.inTransit', inTransit],
            ['coord.delivered', delivered],
          ] as const).map(([key, count], index) => (
            <li key={key}>
              <div><strong>{count}</strong><span>{t(key)}</span></div>
              {index < 4 && <ArrowRight size={14} aria-hidden="true" />}
            </li>
          ))}
        </ol>
      )}

      {totalReceived <= 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          {t('v1.bar.noStock')}
        </p>
      ) : (
        <>
          <div className="v1-bar-track" aria-hidden="true">
            {primaryA && aUnits > 0 && (
              <div
                className="v1-bar-seg v1-bar-seg--site-a"
                style={{ width: pct(aUnits) }}
              />
            )}
            {primaryB && bUnits > 0 && (
              <div
                className="v1-bar-seg v1-bar-seg--site-b"
                style={{ width: pct(bUnits) }}
              />
            )}
            {extraSites.length > 0 && otherUnits > 0 && (
              <div
                className="v1-bar-seg v1-bar-seg--other"
                style={{ width: pct(otherUnits) }}
              />
            )}
            {inTransit > 0 && (
              <div className="v1-bar-seg v1-bar-seg--transit" style={{ width: pct(inTransit) }} />
            )}
            {delivered > 0 && (
              <div className="v1-bar-seg v1-bar-seg--delivered" style={{ width: pct(delivered) }} />
            )}
            {available > 0 && (
              <div
                className="v1-bar-seg v1-bar-seg--available"
                style={{ width: pct(available) }}
              />
            )}
          </div>

          <div className="v1-bar-legend tabular-nums">
            {primaryA && (
              <span className="v1-bar-legend-item">
                <span className="v1-legend-swatch v1-legend-swatch--site-a" aria-hidden="true" />
                <span>
                  {t('coord.siteLabel', { site: primaryA.site })} <strong>{aUnits}</strong>
                </span>
              </span>
            )}
            {primaryB && (
              <span className="v1-bar-legend-item">
                <span className="v1-legend-swatch v1-legend-swatch--site-b" aria-hidden="true" />
                <span>
                  {t('coord.siteLabel', { site: primaryB.site })} <strong>{bUnits}</strong>
                </span>
              </span>
            )}
            {extraSites.length > 0 && (
              <span className="v1-bar-legend-item">
                <span className="v1-legend-swatch v1-legend-swatch--other" aria-hidden="true" />
                <span>
                  {t('v1.bar.otherSites')} <strong>{otherUnits}</strong>
                </span>
              </span>
            )}
            <span className="v1-bar-legend-item">
              <span className="v1-legend-swatch v1-legend-swatch--transit" aria-hidden="true" />
              <span>{t('coord.inTransit')} <strong>{inTransit}</strong></span>
            </span>
            <span className="v1-bar-legend-item">
              <span className="v1-legend-swatch v1-legend-swatch--delivered" aria-hidden="true" />
              <span>{t('coord.delivered')} <strong>{delivered}</strong></span>
            </span>
            <span className="v1-bar-legend-item">
              <span className="v1-legend-swatch v1-legend-swatch--available" aria-hidden="true" />
              <span>
                {t('coord.available')} <strong>{available}</strong>
              </span>
            </span>
          </div>
        </>
      )}
    </div>
  );
}
