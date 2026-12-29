export type Attachment = { name: string; kind: "image" | "text"; data: string };

export type UploadLimits = {
  code_zip_mb: number;
  document_mb: number;
  image_mb: number;
  max_chat_attachments: number;
  max_chat_images: number;
  max_chat_zips: number;
};

const DEFAULT_LIMITS: UploadLimits = {
  code_zip_mb: 250,
  document_mb: 100,
  image_mb: 25,
  max_chat_attachments: 8,
  max_chat_images: 4,
  max_chat_zips: 2,
};

function extension(name: string) {
  return name.toLowerCase().split(".").pop() || "";
}

function uploadTextFile(file: File, onProgress?: (percent: number) => void): Promise<Attachment> {
  return new Promise((resolve, reject) => {
    const body = new FormData();
    body.set("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/extract");
    xhr.responseType = "json";
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onerror = () => reject(new Error(`Network error while uploading ${file.name}`));
    xhr.onabort = () => reject(new Error(`Upload cancelled: ${file.name}`));
    xhr.onload = () => {
      const data = xhr.response;
      if (xhr.status >= 200 && xhr.status < 300 && data) resolve(data as Attachment);
      else reject(new Error(typeof data?.detail === "string" ? data.detail : `Could not attach ${file.name} (${xhr.status})`));
    };
    xhr.send(body);
  });
}

export async function readAttachment(
  file: File,
  onProgress?: (percent: number) => void,
  limits: UploadLimits = DEFAULT_LIMITS,
): Promise<Attachment> {
  if (!file.size) throw new Error(`${file.name} is empty.`);
  const ext = extension(file.name);
  const isImage = file.type.startsWith("image/") || ["png", "jpg", "jpeg", "webp"].includes(ext);
  const isZip = ext === "zip";
  const maxMb = isImage ? limits.image_mb : isZip ? limits.code_zip_mb : limits.document_mb;
  if (file.size > maxMb * 1024 * 1024) {
    throw new Error(`${file.name} is ${(file.size / (1024 * 1024)).toFixed(1)} MB. The limit for this file type is ${maxMb} MB.`);
  }

  if (isImage) {
    // Downscale before adding image bytes to the chat request.
    const bitmap = await createImageBitmap(file);
    try {
      const scale = Math.min(1, 1536 / Math.max(bitmap.width, bitmap.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("This browser could not prepare the image for Eshu.");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const displayName = /\.jpe?g$/i.test(file.name) ? file.name : `${file.name.replace(/\.[^.]*$/, "") || "image"}.jpg`;
      return { name: displayName, kind: "image", data: canvas.toDataURL("image/jpeg", 0.85).split(",")[1] };
    } finally {
      bitmap.close();
    }
  }
  return uploadTextFile(file, onProgress);
}

export function Attached({ items, onRemove }: { items: Attachment[]; onRemove?: (i: number) => void }) {
  return (
    <div className="attached">
      {items.map((a, i) => <span key={i}>
        {a.kind === "image" ? <img src={`data:image/jpeg;base64,${a.data}`} alt={a.name} /> : `📄 ${a.name}`}
        {onRemove && <button aria-label={`Remove ${a.name}`} onClick={() => onRemove(i)}>✕</button>}
      </span>)}
    </div>
  );
}
