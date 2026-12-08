#pragma once

#include <array>
#include <cstdint>
#include <cstring>
#include <memory>

#include <rex/hash.h>
#include <rex/ui/d3d12/d3d12_util.h>

namespace rex::graphics::d3d12 {

// Each live binding pins one immutable slot. Replacing it retires that slot
// against the current submission, including all previous draws recorded in it.
class NativeConstantBuffers {
 public:
  enum class Kind { System, Vertex, Pixel, BoolLoop, Fetch, VertexDescriptors, PixelDescriptors };

  uint8_t* Request(ID3D12Device* device, Kind kind, size_t bytes, uint64_t completed,
                   uint64_t current, D3D12_GPU_VIRTUAL_ADDRESS& address) {
    const auto bank_index = size_t(kind);
    if (bytes > kStrides[bank_index] || !EnsureBuffer(device)) {
      return nullptr;
    }
    auto& bank = banks_[bank_index];
    if (!bytes) {
      Retire(kind, current);
      address = gpu_address_;
      return mapping_;
    }
    if (kind == Kind::Vertex || kind == Kind::Pixel) {
      return nullptr;
    }
    const auto slot = bank.next;
    if (slot == bank.live || bank.retired[slot] > completed) {
      return nullptr;
    }
    Retire(kind, current);
    bank.live = slot;
    bank.next = (slot + 1) % kSlots;
    const size_t offset = SlotOffset(bank_index, slot);
    address = gpu_address_ + offset;
    return mapping_ + offset;
  }

  bool FindOrUploadFloat(ID3D12Device* device, Kind kind, const uint8_t* data,
                         size_t bytes, uint64_t completed, uint64_t current,
                         D3D12_GPU_VIRTUAL_ADDRESS& address, bool& hit) {
    if (!EnsureBuffer(device)) {
      return false;
    }
    const auto bank_index = size_t(kind);
    auto& bank = banks_[bank_index];
    auto& shadow = float_shadows_[bank_index - size_t(Kind::Vertex)];
    if (!shadow) {
      shadow = std::make_unique<FloatEntry[]>(kSlots);
    }
    const uint64_t hash = XXH3_64bits(data, bytes);
    const size_t bucket = (hash & (kSlots / kWays - 1)) * kWays;
    size_t available = kSlots;
    for (size_t slot = bucket; slot < bucket + kWays; ++slot) {
      const auto& entry = shadow[slot];
      if (entry.bytes == bytes && entry.hash == hash &&
          std::memcmp(entry.payload.data(), data, bytes) == 0) {
        if (bank.live != slot) {
          Retire(kind, current);
          bank.live = slot;
        }
        address = gpu_address_ + SlotOffset(bank_index, slot);
        hit = true;
        return true;
      }
      if (slot != bank.live && bank.retired[slot] <= completed &&
          (available == kSlots || !entry.bytes || bank.retired[slot] < bank.retired[available])) {
        available = slot;
      }
    }
    if (available == kSlots) {
      return false;
    }
    Retire(kind, current);
    bank.live = available;
    auto& entry = shadow[available];
    entry.hash = hash;
    entry.bytes = bytes;
    std::memcpy(entry.payload.data(), data, bytes);
    const size_t offset = SlotOffset(bank_index, available);
    std::memcpy(mapping_ + offset, data, bytes);
    address = gpu_address_ + offset;
    hit = false;
    return true;
  }

  void Retire(Kind kind, uint64_t submission) {
    auto& bank = banks_[size_t(kind)];
    if (bank.live != kSlots) {
      bank.retired[bank.live] = submission;
      bank.live = kSlots;
    }
  }

  // Called only by the cache clear path after the queue has drained.
  void Clear() {
    banks_ = {};
    float_shadows_ = {};
    mapping_ = nullptr;
    buffer_.Reset();
  }

 private:
  static constexpr size_t kAlignment = D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT;
  static constexpr size_t kSlots = 128;
  static constexpr size_t kWays = 4;
  static constexpr size_t kFloatBytes = 256 * 4 * sizeof(float);
  static constexpr std::array<size_t, 7> kStrides = {1024, 4096, 4096, 256, 768, 1024, 1024};
  static_assert(kStrides[size_t(Kind::Vertex)] == kFloatBytes);
  static_assert(kStrides[size_t(Kind::Pixel)] == kFloatBytes);
  struct FloatEntry {
    uint64_t hash = 0;
    size_t bytes = 0;
    std::array<uint8_t, kFloatBytes> payload;
  };
  struct Bank {
    std::array<uint64_t, kSlots> retired{};
    size_t live = kSlots;
    size_t next = 0;
  };

  static size_t SlotOffset(size_t bank, size_t slot) {
    size_t offset = kAlignment + slot * kStrides[bank];
    for (size_t i = 0; i < bank; ++i) {
      offset += kStrides[i] * kSlots;
    }
    return offset;
  }

  bool EnsureBuffer(ID3D12Device* device) {
    if (mapping_) {
      return true;
    }
    if (creation_failed_) {
      return false;
    }
    size_t bytes = kAlignment;
    for (auto stride : kStrides) {
      bytes += stride * kSlots;
    }
    D3D12_RESOURCE_DESC description;
    ui::d3d12::util::FillBufferResourceDesc(description, bytes, D3D12_RESOURCE_FLAG_NONE);
    void* mapping = nullptr;
    const D3D12_RANGE no_reads = {};
    if (FAILED(device->CreateCommittedResource(
            &ui::d3d12::util::kHeapPropertiesUpload, D3D12_HEAP_FLAG_NONE, &description,
            D3D12_RESOURCE_STATE_GENERIC_READ, nullptr, IID_PPV_ARGS(&buffer_))) ||
        FAILED(buffer_->Map(0, &no_reads, &mapping))) {
      buffer_.Reset();
      creation_failed_ = true;
      return false;
    }
    mapping_ = static_cast<uint8_t*>(mapping);
    gpu_address_ = buffer_->GetGPUVirtualAddress();
    std::memset(mapping_, 0, kAlignment);
    return true;
  }

  std::array<Bank, kStrides.size()> banks_{};
  std::array<std::unique_ptr<FloatEntry[]>, 2> float_shadows_;
  Microsoft::WRL::ComPtr<ID3D12Resource> buffer_;
  uint8_t* mapping_ = nullptr;
  D3D12_GPU_VIRTUAL_ADDRESS gpu_address_ = 0;
  bool creation_failed_ = false;
};

}  // namespace rex::graphics::d3d12
