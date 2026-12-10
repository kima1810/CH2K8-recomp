"""Exact common-endian specialization of geometry vertex fetches."""
from pathlib import Path
import subprocess
from prepare_native_gpu_sdk import replace_once


def patch_vertex_fetch_v1(text):
    marker='// CH2K8 static vertex endian v1'
    if marker in text:return text
    start=text.index('  // - Endian swap the words.')
    end=text.index('  // - Unpack the format.',start)
    original=text[start:end]
    if original.count('a_.OpSwitch(endian_src);')!=2:
        raise ValueError('Unrecognized vertex endian conversion')
    specialized='''  // CH2K8 static vertex endian v1
  const uint32_t native_endian=GetDxbcShaderModification().vertex.native_vertex_endian;
  if(native_endian) {
    const uint32_t endian=native_endian-1;
    if(endian) {
      const uint32_t swap_temp=PushSystemTemp();
      const auto temp_dest=dxbc::Dest::R(swap_temp,needed_words);
      const auto temp_src=dxbc::Src::R(swap_temp);
      const auto result_dest=dxbc::Dest::R(system_temp_result_,needed_words);
      if(endian==1 || endian==2) {
        a_.OpAnd(temp_dest,result_src,dxbc::Src::LU(0x00FF00FF));
        a_.OpUShR(result_dest,result_src,dxbc::Src::LU(8));
        a_.OpAnd(result_dest,result_src,dxbc::Src::LU(0x00FF00FF));
        a_.OpUMAd(result_dest,temp_src,dxbc::Src::LU(256),result_src);
      }
      if(endian==2 || endian==3) {
        a_.OpUShR(temp_dest,result_src,dxbc::Src::LU(16));
        a_.OpBFI(result_dest,dxbc::Src::LU(16),dxbc::Src::LU(16),result_src,temp_src);
      }
      PopSystemTemp();
    }
  } else {
'''
    return text[:start]+specialized+original+'  }\n\n'+text[end:]


def patch_vertex_fetch_memory(text):
    text=patch_vertex_fetch_v1(text)
    marker='// CH2K8 static vertex memory binding v1'
    if marker in text:return text
    site='  a_.OpAnd(dxbc::Dest::R(system_temp_result_, 0b0001), LoadFlagsSystemConstant(),\n           dxbc::Src::LU(kSysFlag_SharedMemoryIsUAV));\n  a_.OpIf(false, dxbc::Src::R(system_temp_result_, dxbc::Src::kXXXX));'
    text=replace_once(text,site,'''  // CH2K8 static vertex memory binding v1
  const uint32_t native_memory=GetDxbcShaderModification().vertex.native_vertex_memory;
  if(!native_memory) {
'''+site+'\n  }')
    start=text.index(marker)
    end=text.index('  dxbc::Src result_src',start)
    part=text[start:end]
    part=replace_once(part,'    if (i) {','    if(native_memory && i!=native_memory-1)continue;\n    if (!native_memory && i) {')
    part=replace_once(part,'  a_.OpEndIf();','  if(!native_memory)a_.OpEndIf();')
    return text[:start]+part+text[end:]


def patch_vertex_fetch_rtv_signs(text):
    text = patch_vertex_fetch_memory(text)
    marker = '// CH2K8 static RTV texture signs'
    if marker in text:
        return text
    return replace_once(text, '    uint32_t signs_shift = (tfetch_index & 3) * 8;', f'''    {marker}
    if (current_shader().type() == xenos::ShaderType::kPixel && !edram_rov_used_ &&
        tfetch_index < ch2k8::kRtvTextureSigns.size() &&
        GetDxbcShaderModification().pixel.native_pixel_state == ch2k8::kRtvStaticTextureSigns) {{
      signs_uint_src = dxbc::Src::LU(ch2k8::kRtvTextureSigns[0]);
    }}
    uint32_t signs_shift = (tfetch_index & 3) * 8;''')


def patch_vertex_fetch(text):
    text = patch_vertex_fetch_rtv_signs(text)
    if '  const bool static_rtv_fetch = ' in text:
        return text
    text = replace_once(text, '  uint32_t tfetch_index = instr.operands[1].storage_index;',
                        '''  uint32_t tfetch_index = instr.operands[1].storage_index;
  const bool static_rtv_fetch = current_shader().type() == xenos::ShaderType::kPixel &&
      !edram_rov_used_ && tfetch_index < ch2k8::kRtvTextureSizes.size() &&
      GetDxbcShaderModification().pixel.native_pixel_state == ch2k8::kRtvStaticTextureFetch;
  const auto fetch_size = [&]() {
    return static_rtv_fetch ? dxbc::Src::LU(ch2k8::kRtvTextureSizes[tfetch_index])
                            : RequestTextureFetchConstantWord(tfetch_index, 2);
  };''')
    dynamic_sizes = 'RequestTextureFetchConstantWord(tfetch_index, 2));'
    if text.count(dynamic_sizes) != 4:
        raise ValueError('Unrecognized DXBC texture size reads')
    text = text.replace(dynamic_sizes, 'fetch_size());')
    text = replace_once(text, '        GetDxbcShaderModification().pixel.native_pixel_state == ch2k8::kRtvStaticTextureSigns)',
                        '        ch2k8::HasRtvStaticTextureSigns(GetDxbcShaderModification().pixel.native_pixel_state))')
    text = replace_once(text, '''        a_.OpIBFE(lod_dest, dxbc::Src::LU(10), dxbc::Src::LU(12),
                  RequestTextureFetchConstantWord(tfetch_index, 4));''',
                        '''        a_.OpIBFE(lod_dest, dxbc::Src::LU(10), dxbc::Src::LU(12),
                  static_rtv_fetch ? dxbc::Src::LU(0) : RequestTextureFetchConstantWord(tfetch_index, 4));''')
    return replace_once(text, '''    a_.OpIBFE(dxbc::Dest::R(exp_adjust_temp, 0b0001), dxbc::Src::LU(6), dxbc::Src::LU(13),
              RequestTextureFetchConstantWord(tfetch_index, 3));''',
                        '''    a_.OpIBFE(dxbc::Dest::R(exp_adjust_temp, 0b0001), dxbc::Src::LU(6), dxbc::Src::LU(13),
              static_rtv_fetch ? dxbc::Src::LU(0) : RequestTextureFetchConstantWord(tfetch_index, 3));''')


def prepare_native_vertex(source):
    relative='src/graphics/pipeline/shader/dxbc_translator_fetch.cpp'
    original=subprocess.check_output(['git','-C',str(source),'show','HEAD:'+relative],text=True)
    expected=patch_vertex_fetch(original)
    path=source/relative
    if path.read_text(encoding='utf-8') not in (original,patch_vertex_fetch_v1(original),
                                               patch_vertex_fetch_memory(original),
                                               patch_vertex_fetch_rtv_signs(original),expected):
        raise ValueError('Unreviewed native vertex shader source')
    if path.read_text(encoding='utf-8')!=expected:
        path.write_text(expected,encoding='utf-8',newline='\n')
