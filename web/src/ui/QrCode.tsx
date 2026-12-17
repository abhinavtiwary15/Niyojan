import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { useLocale } from '../i18n/locale';

interface QrCodeProps {
  value: string;
  label: string;
  size?: number;
}

export function QrCode({ value, label, size = 148 }: QrCodeProps) {
  const { t } = useLocale();
  const [dataUrl, setDataUrl] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    QRCode.toDataURL(value, {
      width: size,
      margin: 1,
      errorCorrectionLevel: 'M',
      color: {
        dark: '#0f172a',
        light: '#ffffff',
      },
    })
      .then((url) => {
        if (active) setDataUrl(url);
      })
      .catch(() => {
        if (active) setDataUrl(null);
      });
    return () => {
      active = false;
    };
  }, [value, size]);

  if (!dataUrl) {
    return (
      <div
        className="qr-placeholder"
        style={{ width: size, height: size }}
        aria-label={label}
      >
        {t('qr.generating')}
      </div>
    );
  }

  return (
    <img
      src={dataUrl}
      width={size}
      height={size}
      alt={label}
      className="qr-image"
    />
  );
}
