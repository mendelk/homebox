<script setup lang="ts">
  import { useI18n } from "vue-i18n";
  import { toast } from "@/components/ui/sonner";
  import { DialogID } from "@/components/ui/dialog-provider/utils";
  import { useDialog } from "@/components/ui/dialog-provider";
  import BaseContainer from "@/components/Base/Container.vue";
  import BaseSectionHeader from "@/components/Base/SectionHeader.vue";
  import ItemCard from "~/components/Item/Card.vue";
  import { Button } from "@/components/ui/button";
  import { Input } from "@/components/ui/input";
  import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
  import MdiPlus from "~icons/mdi/plus";
  import MdiLinkVariant from "~icons/mdi/link-variant";
  import MdiQrcode from "~icons/mdi/qrcode";
  import MdiLoading from "~icons/mdi/loading";
  import type { EntitySummary, EntityUpdate } from "~~/lib/api/types/data-contracts";

  const { t } = useI18n();
  const { openDialog } = useDialog();

  definePageMeta({
    middleware: ["auth"],
  });

  const route = useRoute();
  const api = useUserApi();

  const assetId = computed<string>(() => route.params.id as string);
  const formattedAssetId = computed<string>(() => formatAssetId(assetId.value) || assetId.value);
  const isUnassigned = ref(false);

  const { pending, data: items } = useLazyAsyncData(`asset/${assetId.value}`, async () => {
    isUnassigned.value = false;
    const { data, error } = await api.assets.get(assetId.value);
    if (error) {
      toast.error(t("items.toast.failed_to_load_asset"));
      navigateTo("/home");
      return [];
    }
    switch (data.total) {
      case 0:
        isUnassigned.value = true;
        return [];
      case 1:
        navigateTo(`/item/${data.items[0]!.id}`, { replace: true, redirectCode: 302 });
        return [];
      default:
        return data.items;
    }
  });

  // Search existing items to attach this unassigned asset ID
  const searchQuery = ref("");
  const searchResults = ref<EntitySummary[]>([]);
  const searching = ref(false);
  const attachingId = ref<string | null>(null);
  let searchTimer: ReturnType<typeof setTimeout> | null = null;

  async function runSearch(q: string) {
    searching.value = true;
    try {
      const { data, error } = await api.items.query({
        q: q.trim() || undefined,
        pageSize: 20,
      });
      if (!error && data) {
        searchResults.value = data.items ?? [];
      }
    } finally {
      searching.value = false;
    }
  }

  watch(
    isUnassigned,
    unassigned => {
      if (unassigned) {
        runSearch("");
      }
    },
    { immediate: true }
  );

  watch(searchQuery, val => {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => runSearch(val), 250);
  });

  function createNewWithAssetId() {
    openDialog(DialogID.CreateEntity, {
      params: {
        baseType: "item",
        assetId: formattedAssetId.value,
      },
    });
  }

  async function attachToItem(summary: EntitySummary) {
    if (attachingId.value) return;
    attachingId.value = summary.id;
    try {
      const { data: full, error: fetchError } = await api.items.get(summary.id);
      if (fetchError || !full) {
        toast.error(t("items.toast.failed_save"));
        return;
      }

      const payload: EntityUpdate = {
        ...full,
        parentId: full.parent?.id || full.location?.id || null,
        locationId: full.parent?.id && full.location?.id ? full.location.id : null,
        tagIds: full.tags?.map(tag => tag.id) ?? [],
        assetId: formattedAssetId.value,
        entityTypeId: full.entityType?.id,
      };

      const { error: updateError } = await api.items.update(full.id, payload);
      if (updateError) {
        toast.error(t("items.toast.failed_save"));
        return;
      }

      toast.success(`Assigned Asset ID #${formattedAssetId.value} to ${full.name}`);
      navigateTo(`/item/${full.id}`, { replace: true });
    } finally {
      attachingId.value = null;
    }
  }
</script>

<template>
  <BaseContainer>
    <section v-if="!pending && isUnassigned" class="mx-auto max-w-2xl space-y-6">
      <Card>
        <CardHeader>
          <div class="flex items-center gap-3">
            <div class="flex size-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <MdiQrcode class="size-6" />
            </div>
            <div>
              <CardTitle>Unassigned Asset ID: #{{ formattedAssetId }}</CardTitle>
              <CardDescription>
                No item is linked to this QR code yet. Create a new item with this Asset ID or attach it to an existing
                item below.
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <Button class="w-full sm:w-auto" @click="createNewWithAssetId">
            <MdiPlus class="mr-2 size-4" />
            Create New Item with #{{ formattedAssetId }}
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle as="h2">Attach to Existing Item</CardTitle>
          <CardDescription>Search for an existing item to assign #{{ formattedAssetId }} to it.</CardDescription>
        </CardHeader>
        <CardContent class="space-y-4">
          <Input
            v-model="searchQuery"
            type="search"
            placeholder="Search items by name, location, or description..."
          />

          <div v-if="searching" class="flex items-center gap-2 text-sm text-muted-foreground">
            <MdiLoading class="size-4 animate-spin" />
            <span>{{ $t("global.loading") }}</span>
          </div>

          <div v-else-if="searchResults.length === 0" class="text-sm text-muted-foreground">
            No items found.
          </div>

          <ul v-else class="divide-y rounded-md border">
            <li
              v-for="candidate in searchResults"
              :key="candidate.id"
              class="flex items-center justify-between gap-3 p-3"
            >
              <div class="min-w-0 flex-1">
                <p class="truncate font-medium">{{ candidate.name }}</p>
                <p class="truncate text-xs text-muted-foreground">
                  <span v-if="candidate.location?.name">{{ candidate.location.name }}</span>
                  <span v-if="candidate.assetId && candidate.assetId !== '000-000'">
                    {{ candidate.location?.name ? " · " : "" }}Current ID: #{{ candidate.assetId }}
                  </span>
                </p>
              </div>
              <Button
                size="sm"
                variant="outline"
                :disabled="attachingId !== null"
                @click="attachToItem(candidate)"
              >
                <MdiLoading v-if="attachingId === candidate.id" class="mr-1.5 size-4 animate-spin" />
                <MdiLinkVariant v-else class="mr-1.5 size-4" />
                Attach
              </Button>
            </li>
          </ul>
        </CardContent>
      </Card>
    </section>

    <section v-else-if="!pending && items && items.length > 0">
      <BaseSectionHeader class="mb-5"> {{ $t("items.associated_with_multiple") }} </BaseSectionHeader>
      <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <ItemCard v-for="item in items" :key="item.id" :item="item" />
      </div>
    </section>
  </BaseContainer>
</template>
