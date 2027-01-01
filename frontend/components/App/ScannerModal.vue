<template>
  <Dialog :dialog-id="DialogID.Scanner">
    <DialogScrollContent>
      <DialogHeader>
        <DialogTitle>{{ t("scanner.title") }}</DialogTitle>
      </DialogHeader>
      <div>
        <!-- Foreground text reads well on the light red box in every theme except
             "coffee", whose foreground is too dark there; it keeps the red text. -->
        <div
          v-if="errorMessage"
          class="mb-5 flex items-center gap-2 rounded-md border border-destructive bg-destructive/10 p-4 text-foreground [.theme-coffee_&]:text-destructive"
          role="alert"
        >
          <MdiAlertCircleOutline class="shrink-0 text-destructive" aria-hidden="true" />
          <span class="text-sm font-medium">{{ errorMessage }}</span>
        </div>
        <div
          v-if="detectedBarcode"
          class="mb-5 flex flex-col items-center gap-2 rounded-md border border-accent-foreground bg-accent p-4 text-accent-foreground"
          role="alert"
        >
          <div class="flex">
            <MdiBarcode class="mr-2" />
            <span class="flex-1 text-center text-sm font-medium">
              {{ detectedBarcodeType }} {{ $t("scanner.barcode_detected_message") }}:
              <strong>{{ detectedBarcode }}</strong>
            </span>
          </div>

          <ButtonGroup>
            <Button :disabled="loading" type="submit" @click="handleButtonClick">
              {{ $t("scanner.barcode_fetch_data") }}
            </Button>
          </ButtonGroup>
        </div>
        <!-- eslint-disable-next-line tailwindcss/no-custom-classname -->
        <video
          ref="video"
          class="aspect-video w-full rounded-lg bg-muted object-cover shadow"
          autoplay
          muted
          playsinline
          poster="data:image/gif,AAAA"
        />
        <div class="mt-4 flex flex-col gap-3">
          <Select v-model="selectedSource">
            <SelectTrigger class="w-full" :aria-label="t('scanner.select_video_source')">
              <SelectValue :placeholder="t('scanner.select_video_source')" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem v-for="source in sources" :key="source.deviceId" :value="source.deviceId">
                {{ source.label }}
              </SelectItem>
            </SelectContent>
          </Select>
          <Button variant="outline" class="w-full" @click="openArMode">
            <MdiCameraOutline class="mr-2" />
            {{ t("scanner_ar.ar_mode") }}
          </Button>
        </div>
      </div>
    </DialogScrollContent>
  </Dialog>
</template>

<script setup lang="ts">
  import { computed, onMounted, onUnmounted, ref, watch } from "vue";
  import { BarcodeDetector } from "barcode-detector";
  import { useI18n } from "vue-i18n";
  import { DialogID } from "@/components/ui/dialog-provider/utils";
  import { Dialog, DialogHeader, DialogScrollContent, DialogTitle } from "@/components/ui/dialog";
  import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
  import { Button, ButtonGroup } from "@/components/ui/button";
  import MdiBarcode from "~icons/mdi/barcode";
  import MdiAlertCircleOutline from "~icons/mdi/alert-circle-outline";
  import MdiCameraOutline from "~icons/mdi/camera-outline";
  import { useDialog } from "@/components/ui/dialog-provider";

  const { t } = useI18n();
  const { activeDialog, openDialog, closeDialog, registerOpenDialogCallback } = useDialog();
  const open = computed(() => activeDialog && activeDialog.value === DialogID.Scanner);
  const scanMode = ref<"navigate" | "select-asset">("navigate");

  onMounted(() => {
    const cleanup = registerOpenDialogCallback(DialogID.Scanner, params => {
      scanMode.value = params?.mode ?? "navigate";
    });
    onUnmounted(cleanup);
  });

  const sources = ref<MediaDeviceInfo[]>([]);
  const selectedSource = ref<string | null>(null);
  const loading = ref(false);
  const video = ref<HTMLVideoElement>();
  const errorMessage = ref<string | null>(null);
  const detectedBarcode = ref<string>("");
  const detectedBarcodeType = ref<string>("");

  const LAST_USED_DEVICE_ID_KEY = "homebox:lastUsedDeviceId";
  const PRODUCT_BARCODE_FORMATS = new Set(["ean_13", "upc_a", "upc_e", "ean_8"]);
  const TWO_D_FORMATS = new Set(["qr_code", "data_matrix", "aztec", "pdf417"]);

  let detector: BarcodeDetector | null = null;
  let activeStream: MediaStream | null = null;
  let scanTimer: ReturnType<typeof setTimeout> | null = null;
  let scanSession = 0;

  const handleError = (error: unknown) => {
    console.error("Scanner error:", error);
    errorMessage.value = t("scanner.error");
  };

  const handleButtonClick = () => {
    openDialog(DialogID.ProductImport, { params: { barcode: detectedBarcode.value } });
  };

  const openArMode = () => {
    closeDialog(DialogID.Scanner);
    navigateTo("/scanner-ar");
  };

  const stopStream = () => {
    scanSession++;
    if (scanTimer) {
      clearTimeout(scanTimer);
      scanTimer = null;
    }
    if (activeStream) {
      activeStream.getTracks().forEach(track => track.stop());
      activeStream = null;
    }
    if (video.value) {
      video.value.srcObject = null;
    }
  };

  const stopScanner = () => {
    stopStream();
    sources.value = [];
    selectedSource.value = null;
    loading.value = false;
  };

  const startScanner = async () => {
    errorMessage.value = null;
    if (!(navigator && navigator.mediaDevices && "enumerateDevices" in navigator.mediaDevices)) {
      errorMessage.value = t("scanner.unsupported");
      return;
    }

    try {
      if (!detector) {
        detector = new BarcodeDetector({
          formats: ["qr_code", "data_matrix", "aztec", "pdf417", "ean_13", "upc_a", "upc_e", "ean_8", "code_128", "code_39"],
        });
      }

      // Request camera permission first so device labels are populated
      try {
        const permStream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
        });
        permStream.getTracks().forEach(track => track.stop());
      } catch (err: unknown) {
        if (err instanceof Error && err.name === "NotAllowedError") {
          errorMessage.value = t("scanner.permission_denied");
          return;
        }
        throw err;
      }

      const allDevices = await navigator.mediaDevices.enumerateDevices();
      const devices = allDevices.filter(d => d.kind === "videoinput");
      sources.value = devices;

      if (devices.length > 0) {
        let lastUsedDeviceId: string | null = null;
        try {
          lastUsedDeviceId = localStorage.getItem(LAST_USED_DEVICE_ID_KEY);
        } catch (e) {
          console.debug("failed to read selected camera", e);
        }

        selectedSource.value = devices[0]!.deviceId;
        for (const device of devices) {
          if (device.deviceId === lastUsedDeviceId) {
            selectedSource.value = device.deviceId;
            break;
          } else if (device.label.toLowerCase().includes("back") || device.label.toLowerCase().includes("rear")) {
            selectedSource.value = device.deviceId;
          }
        }
      } else {
        errorMessage.value = t("scanner.no_sources");
      }
    } catch (err) {
      handleError(err);
    }
  };

  function handleDetected(rawText: string, format: string): boolean {
    if (loading.value) return false;
    loading.value = true;
    try {
      const is2D = TWO_D_FORMATS.has(format);
      // URL-agnostic asset ID detection (bare "000-042", QR digits, or /a/<id> on any host)
      const scannedAssetId = parseAssetIdScan(rawText, is2D);

      if (scanMode.value === "select-asset") {
        if (!scannedAssetId) {
          loading.value = false;
          return false;
        }
        stopStream();
        closeDialog(DialogID.Scanner, { assetId: scannedAssetId });
        return true;
      }

      if (scannedAssetId) {
        stopStream();
        closeDialog(DialogID.Scanner);
        navigateTo(`/assets/${scannedAssetId}`);
        return true;
      }

      const url = parseScanResult(rawText);
      if (url && url.pathname.startsWith("/")) {
        const sanitizedPath = url.pathname.replace(/[^a-zA-Z0-9-_/]/g, "");
        stopStream();
        closeDialog(DialogID.Scanner);
        navigateTo(sanitizedPath);
        return true;
      }

      if (PRODUCT_BARCODE_FORMATS.has(format)) {
        detectedBarcode.value = rawText;
        detectedBarcodeType.value = format.toUpperCase().replaceAll("_", "-");
        loading.value = false;
        return false;
      }

      errorMessage.value = t("scanner.invalid_url");
      loading.value = false;
      return false;
    } catch (err) {
      handleError(err);
      loading.value = false;
      return false;
    }
  }

  watch(open, async isOpen => {
    if (isOpen) {
      detectedBarcode.value = "";
      await startScanner();
    } else {
      stopScanner();
    }
  });

  watch(selectedSource, async newSource => {
    if (!open.value || !newSource) return;
    stopStream();
    const session = scanSession;

    try {
      localStorage.setItem(LAST_USED_DEVICE_ID_KEY, newSource);
    } catch (e) {
      console.warn("failed to persist selected camera", e);
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          deviceId: { exact: newSource },
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      if (session !== scanSession || !open.value || !video.value) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }

      activeStream = stream;
      video.value.srcObject = stream;
      await video.value.play();

      const scanLoop = async () => {
        if (session !== scanSession || !open.value || !video.value || !detector) return;
        try {
          if (video.value.readyState >= 2 && video.value.videoWidth > 0 && !loading.value) {
            const barcodes = await detector.detect(video.value);
            for (const barcode of barcodes) {
              if (barcode.rawValue && handleDetected(barcode.rawValue, barcode.format)) {
                return;
              }
            }
          }
        } catch (err) {
          console.debug("Frame detect error:", err);
        }
        if (session === scanSession && open.value) {
          scanTimer = setTimeout(scanLoop, 100);
        }
      };

      scanLoop();
    } catch (err) {
      handleError(err);
    }
  });

  onUnmounted(() => {
    stopScanner();
  });
</script>
