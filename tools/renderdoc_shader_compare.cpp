// Controlled offline shader comparison; never injects or changes live settings.
#include "renderdoc_replay.h"
#include <algorithm>
#include <charconv>
#include <cstdio>
#include <fstream>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>
REPLAY_PROGRAM_MARKER();
static void collect(const rdcarray<ActionDescription>& actions, std::vector<unsigned>& ids,
                    bool compute_only) {
  for (const auto& action : actions) {
    if (!compute_only || (action.flags & ActionFlags::Dispatch) == ActionFlags::Dispatch)
      ids.push_back(action.eventId);
    collect(action.children, ids, compute_only);
  }
}

struct Attachment {
  ResourceId resource;
  Subresource subresource;
  bool color;
};

struct BufferRange {
  uint64_t offset = 0;
  uint64_t length = 0;
};

static std::optional<BufferRange> ParseBufferRange(std::string_view range) {
  const auto colon = range.find(':');
  if (colon == std::string_view::npos) return std::nullopt;
  auto parse = [](std::string_view field, uint64_t& result) {
    const int radix = field.substr(0, 2) == "0x" ? 16 : 10;
    if (radix == 16) field.remove_prefix(2);
    if (field.empty()) return false;
    const auto end = field.data() + field.size();
    const auto parsed = std::from_chars(field.data(), end, result, radix);
    return parsed.ec == std::errc() && parsed.ptr == end;
  };
  BufferRange result;
  if (!parse(range.substr(0, colon), result.offset) ||
      !parse(range.substr(colon + 1), result.length) || !result.length) {
    return std::nullopt;
  }
  return result;
}

static std::optional<Descriptor> DispatchBufferUav(IReplayController& controller,
                                                   BufferRange range) {
  const DescriptorAccess* uav = nullptr;
  for (const auto& access : controller.GetDescriptorAccess()) {
    if (access.stage != ShaderStage::Compute || access.staticallyUnused ||
        CategoryForDescriptorType(access.type) != DescriptorCategory::ReadWriteResource) {
      continue;
    }
    if (uav) return std::nullopt;
    uav = &access;
  }
  if (!uav || (uav->type != DescriptorType::ReadWriteBuffer &&
               uav->type != DescriptorType::ReadWriteTypedBuffer)) {
    return std::nullopt;
  }
  const auto views = controller.GetDescriptors(uav->descriptorStore, {DescriptorRange(*uav)});
  if (views.size() != 1) return std::nullopt;
  const auto& view = views[0];
  const auto& buffers = controller.GetBuffers();
  const auto buffer = std::find_if(buffers.begin(), buffers.end(), [&](const auto& item) {
    return item.resourceId == view.resource;
  });
  if (buffer == buffers.end() || view.byteOffset > buffer->length ||
      view.byteSize > buffer->length - view.byteOffset ||
      range.offset > view.byteSize || range.length > view.byteSize - range.offset) {
    return std::nullopt;
  }
  return view;
}

static std::vector<Attachment> BoundAttachments(IReplayController& controller) {
  const auto* pipeline = controller.GetD3D12PipelineState();
  if (!pipeline) return {};
  const auto textures = controller.GetTextures();
  std::vector<Attachment> result;
  auto append = [&](const Descriptor& view, bool color) {
    if (view.resource == ResourceId()) return true;
    const auto texture = std::find_if(textures.begin(), textures.end(), [&](const auto& item) {
      return item.resourceId == view.resource;
    });
    if (texture == textures.end() || view.numSlices == 0 || view.numMips != 1 ||
        texture->type == TextureType::Texture3D || view.firstMip >= texture->mips ||
        uint32_t(view.firstSlice) + view.numSlices > texture->arraysize || !texture->msSamp) {
      return false;
    }
    for (uint32_t slice = view.firstSlice; slice < uint32_t(view.firstSlice) + view.numSlices; ++slice) {
      for (uint32_t sample = 0; sample < texture->msSamp; ++sample) {
        result.push_back({view.resource, Subresource(view.firstMip, slice, sample), color});
      }
    }
    return true;
  };
  for (const auto& color : pipeline->outputMerger.renderTargets) {
    if (!append(color, true)) return {};
  }
  if (!append(pipeline->outputMerger.depthTarget, false)) return {};
  return result;
}

int main(int argc,char **argv) {
  bool vertex = false, rtv = false, compute = false;
  std::optional<BufferRange> compute_uav;
  while (argc > 1) {
    const std::string option = argv[argc - 1];
    if (option == "--vertex") vertex = true;
    else if (option == "--rtv") rtv = true;
    else if (option == "--compute") compute = true;
    else if (option.rfind("--compute-uav=", 0) == 0) {
      if (compute_uav) return 1;
      compute_uav = ParseBufferRange(std::string_view(option).substr(14));
      if (!compute_uav) return 1;
    }
    else break;
    --argc;
  }
  if((argc!=5 && argc!=6) || ((compute || compute_uav) && (vertex || rtv)) ||
      (compute && compute_uav)) {
    puts("Usage: shader_compare capture.rdc event[,event...] candidate.dxbc output-prefix [control.dxbc] [--vertex] [--rtv] [--compute | --compute-uav=offset:length]");
    return 1;
  }
  compute |= compute_uav.has_value();
  std::vector<unsigned> requested_events;
  std::string_view events = argv[2];
  while (!events.empty()) {
    const auto comma = events.find(',');
    const auto token = events.substr(0, comma);
    unsigned event = 0;
    const auto parsed = std::from_chars(token.data(), token.data() + token.size(), event);
    if (parsed.ec != std::errc() || parsed.ptr != token.data() + token.size() || !event) return 1;
    requested_events.push_back(event);
    if (comma == std::string_view::npos) break;
    events.remove_prefix(comma + 1);
    if (events.empty()) return 1;
  }
  if (requested_events.empty() || (!rtv && !compute && requested_events.size() != 1)) return 1;
  const auto stage = compute ? ShaderStage::Compute : vertex ? ShaderStage::Vertex : ShaderStage::Pixel;
  RENDERDOC_InitialiseReplay(GlobalEnvironment{},{});
  auto file=RENDERDOC_OpenCaptureFile();
  if(!file->OpenFile(argv[1],"rdc").OK()) return 2;
  auto opened=file->OpenCapture(ReplayOptions{});
  if(!opened.first.OK()) return 3;
  auto controller=opened.second;
  const auto target=requested_events.front();
  controller->SetFrameEvent(target,true);
  const auto state=controller->GetD3D12PipelineState();
  if(!state) return 4;
  const auto &selected = compute ? state->computeShader : vertex ? state->vertexShader : state->pixelShader;
  if(!selected.reflection)return 4;
  const auto original=selected.resourceId;
  std::ifstream input(argv[3],std::ios::binary|std::ios::ate);
  if(!input) return 5;
  bytebuf bytes;bytes.resize(size_t(input.tellg()));input.seekg(0);
  input.read(reinterpret_cast<char*>(bytes.data()),bytes.size());
  auto built=controller->BuildTargetShader("main",ShaderEncoding::DXBC,bytes,{},stage);
  if(built.first==ResourceId()) {printf("Build failed: %s\n",built.second.c_str());return 6;}
  ResourceId control;
  if(argc==6) {
    std::ifstream source(argv[5],std::ios::binary|std::ios::ate);
    if(!source) return 5;
    bytebuf data;data.resize(size_t(source.tellg()));source.seekg(0);
    source.read(reinterpret_cast<char*>(data.data()),data.size());
    auto baseline=controller->BuildTargetShader("main",ShaderEncoding::DXBC,data,{},stage);
    if(baseline.first==ResourceId()) return 6;
    control=baseline.first;puts("Control shader: supplied bytecode");
  }
  auto set_control=[&]() {
    if(control==ResourceId()) controller->RemoveReplacement(original);
    else controller->ReplaceResource(original,control);
  };
  ResourceId edram;
  for(const auto &r:controller->GetResources())
    if(r.name=="EDRAM Buffer") {edram=r.resourceId;break;}
  if(!rtv && !compute_uav && edram==ResourceId()) {puts("EDRAM buffer missing");return 7;}
  std::vector<unsigned> ids;
  collect(controller->GetRootActions(), ids, compute);
  std::sort(ids.begin(),ids.end());
  if (ids.empty()) return 7;
  const std::vector<unsigned> checks = rtv || compute ? requested_events :
      std::vector<unsigned>{ids[ids.size()/3], target, ids.back()};
  for(auto event:checks) {
    if (!std::binary_search(ids.begin(), ids.end(), event)) return 7;
    controller->RemoveReplacement(original);controller->SetFrameEvent(event,true);
    if (compute) {
      const auto* dispatch = controller->GetD3D12PipelineState();
      if (!dispatch || dispatch->computeShader.resourceId != original) {
        printf("Checkpoint %u uses a different compute shader\n", event);
        return 7;
      }
    }
    if (rtv) {
      const auto attachments = BoundAttachments(*controller);
      std::vector<bytebuf> baseline;
      size_t verified_bytes = 0;
      bool has_color_data = false;
      for (const auto& attachment : attachments) {
        auto pixels = controller->GetTextureData(attachment.resource, attachment.subresource);
        if (pixels.empty()) return 7;
        has_color_data |= attachment.color && std::any_of(pixels.begin(), pixels.end(),
            [](uint8_t value) { return value != 0; });
        verified_bytes += pixels.size();
        baseline.push_back(std::move(pixels));
      }
      if (!has_color_data) {
        printf("No nonzero color attachment at event %u\n", event);
        return 7;
      }
      auto verify = [&](const char* variant) {
        controller->SetFrameEvent(event, true);
        for (size_t i = 0; i < attachments.size(); ++i) {
          const auto& attachment = attachments[i];
          if (baseline[i] != controller->GetTextureData(attachment.resource, attachment.subresource)) {
            printf("%s differs at event %u, %s subresource %zu\n", variant, event,
                   attachment.color ? "color" : "depth/stencil", i);
            return false;
          }
        }
        return true;
      };
      if (control != ResourceId()) {
        set_control();
        if (!verify("Control")) return 8;
      }
      controller->ReplaceResource(original, built.first);
      if (!verify("Candidate")) return 8;
      printf("RTV attachments identical event=%u subresources=%zu bytes=%zu\n", event,
             attachments.size(), verified_bytes);
      fflush(stdout);
      continue;
    }
    ResourceId output = edram;
    BufferRange range;
    const char* output_name = "EDRAM";
    if (compute_uav) {
      const auto view = DispatchBufferUav(*controller, *compute_uav);
      if (!view) {
        printf("Checkpoint %u requires one bound buffer UAV covering the requested range\n", event);
        return 7;
      }
      output = view->resource;
      range = {view->byteOffset + compute_uav->offset, compute_uav->length};
      output_name = "Compute UAV";
    }
    auto read_output = [&]() { return controller->GetBufferData(output, range.offset, range.length); };
    auto baseline = read_output();
    if (compute_uav) {
      controller->SetFrameEvent(event - 1, true);
      const auto before = read_output();
      if (baseline.size() != range.length || before.size() != range.length || before == baseline) {
        printf("Checkpoint %u shows no observable write to the requested buffer range\n", event);
        return 7;
      }
    }
    if(control!=ResourceId()) {
      set_control();controller->SetFrameEvent(event,true);
      if(baseline!=read_output()) {
        printf("Control differs from original %s at %u\n",output_name,event);return 8;
      }
    }
    controller->ReplaceResource(original,built.first);controller->SetFrameEvent(event,true);
    auto candidate=read_output();
    if(baseline.empty() || (!compute_uav && !std::any_of(baseline.begin(),baseline.end(),
          [](uint8_t value) {return value!=0;})) || baseline!=candidate) {
      size_t differences=0;
      for(size_t i=0;i<std::min(baseline.size(),candidate.size());++i)
        differences+=baseline[i]!=candidate[i];
      printf("%s mismatch event=%u bytes=%zu/%zu differences=%zu\n",output_name,event,baseline.size(),candidate.size(),differences);
      return 8;
    }
    printf("%s identical event=%u bytes=%zu\n",output_name,event,baseline.size());fflush(stdout);
  }
  GPUCounter counter=GPUCounter::EventGPUDuration;bool found=false;
  for(auto id:controller->EnumerateCounters()) {
    const auto d=controller->DescribeCounter(id);
    if(d.name=="GPUTime" && d.unit==CounterUnit::Seconds &&
       d.resultType==CompType::Float && d.resultByteWidth==8) {counter=id;found=true;break;}
  }
  if(!found) return 9;
  std::ofstream out(std::string(argv[4])+"-paired.tsv");
  out<<"trial\tvariant\tevent\tms\n";
  // Warm both pipelines, then alternate measurement order to reduce clock drift.
  for(unsigned trial=0;trial<4;++trial) for(unsigned order=0;order<2;++order) {
    const bool native=bool(order^(trial&1));
    if(native) controller->ReplaceResource(original,built.first);
    else set_control();
    const auto values=controller->FetchCounters({counter});
    if(values.empty()) return 10;
    double total=0,target_ms=0;
    for(const auto &v:values) {
      const auto ms=v.value.d*1000.0;total+=ms;if(v.eventId==target) target_ms=ms;
      if(trial) out<<trial<<'\t'<<(native?"specialized":"original")<<'\t'<<v.eventId<<'\t'<<ms<<'\n';
    }
    printf("trial=%u variant=%s total_ms=%.6f target_ms=%.6f events=%zu\n",trial,native?"specialized":"original",total,target_ms,values.size());fflush(stdout);
  }
  controller->RemoveReplacement(original);controller->FreeTargetResource(built.first);
  if(control!=ResourceId()) controller->FreeTargetResource(control);
  controller->Shutdown();file->Shutdown();RENDERDOC_ShutdownReplay();return 0;
}
