#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
# SPDX-License-Identifier: FSPL-1.0
"""Regenerate std/vk_graphics.fsc from Vulkan-Headers registry/vk.xml (1.4.370).
Only for maintainers. All FicshScript hosts have 64-bit pointers and handles.
"""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

commands = """
CreateAccelerationStructureKHR DestroyAccelerationStructureKHR GetAccelerationStructureBuildSizesKHR
GetAccelerationStructureDeviceAddressKHR CmdBuildAccelerationStructuresKHR
CreateRayTracingPipelinesKHR GetRayTracingShaderGroupHandlesKHR CmdTraceRaysKHR
GetRayTracingShaderGroupStackSizeKHR CmdSetRayTracingPipelineStackSizeKHR DestroyBuffer
CreateImage DestroyImage GetImageMemoryRequirements GetImageMemoryRequirements2 BindImageMemory BindImageMemory2 AllocateMemory FreeMemory
GetMemoryFdPropertiesKHR ImportSemaphoreFdKHR GetSemaphoreFdKHR GetFenceFdKHR SignalSemaphore GetSemaphoreCounterValue
CreateImageView DestroyImageView CreateSampler DestroySampler
CreatePipelineCache DestroyPipelineCache
CreateQueryPool DestroyQueryPool CmdResetQueryPool CmdBeginQuery CmdEndQuery CmdWriteTimestamp GetQueryPoolResults
CreateGraphicsPipelines CreateComputePipelines DestroyPipeline DestroyShaderModule
CreatePipelineLayout DestroyPipelineLayout CreateDescriptorSetLayout DestroyDescriptorSetLayout
GetDescriptorSetLayoutSupport CreateDescriptorPool ResetDescriptorPool DestroyDescriptorPool AllocateDescriptorSets UpdateDescriptorSets
CmdSetCullMode CmdSetFrontFace CmdSetDepthTestEnable CmdSetDepthWriteEnable CmdSetDepthCompareOp
CmdBindDescriptorSets CmdBeginRendering CmdEndRendering CmdSetViewport CmdSetScissor CmdBindPipeline
CmdPushConstants CmdBindVertexBuffers CmdBindIndexBuffer CmdDraw CmdDrawIndexed CmdDrawIndirect
CmdDrawIndirectCount CmdDrawIndexedIndirectCount
CmdDrawIndexedIndirect CmdDrawMeshTasksEXT CmdDrawMeshTasksIndirectEXT CmdDispatch
CmdPipelineBarrier CmdCopyImageToBuffer CmdCopyBufferToImage CmdBlitImage CmdCopyImage CmdClearColorImage
CreateRenderPass DestroyRenderPass CreateFramebuffer DestroyFramebuffer CmdBeginRenderPass CmdEndRenderPass
CreateSwapchainKHR DestroySwapchainKHR GetSwapchainImagesKHR AcquireNextImageKHR QueuePresentKHR
CreateSemaphore DestroySemaphore DeviceWaitIdle CreateFence DestroyFence WaitForFences ResetFences
""".split()
dynamic_commands = {
    "CmdBeginRendering", "CmdEndRendering", "CmdSetCullMode", "CmdSetFrontFace",
    "CmdSetDepthTestEnable", "CmdSetDepthWriteEnable", "CmdSetDepthCompareOp",
}
optional_commands = {
    "GetDescriptorSetLayoutSupport", "GetImageMemoryRequirements2", "BindImageMemory2",
    "GetMemoryFdPropertiesKHR", "ImportSemaphoreFdKHR", "GetSemaphoreFdKHR", "GetFenceFdKHR",
    "SignalSemaphore", "GetSemaphoreCounterValue",
}


def is_vulkan(node):
    return "vulkan" in node.get("api", "vulkan").split(",")


root = ET.parse(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/vulkan/registry/vk.xml")
types = {t.get("name", t.findtext("name")): t for t in root.findall("./types/type") if is_vulkan(t)}
procs = {t.findtext("proto/name"): t for t in root.findall("./commands/command") if is_vulkan(t)}
values = {t.get("name"): t.get("value") for t in root.findall("./enums/enum")}
for group in root.findall("./extensions/extension") + root.findall("./feature"):
    for entry in group.findall("require/enum[@offset]"):
        ext = int(entry.get("extnumber", group.get("number")))
        values[entry.get("name")] = 1_000_000_000 + 1000 * (ext - 1) + int(entry.get("offset"))

# The runtime always passes null for callbacks, descriptor copies and
# inheritance info. Avoid emitting the unused pointer-only types.
names = {
    "VkDeviceSize": "u64", "VkDeviceAddress": "u64", "float": "f32", "char": "u8", "void": "void",
    "size_t": "u64", "uint64_t": "u64", "int64_t": "i64", "int32_t": "i32", "uint32_t": "u32", "int": "i32",
    "VkPipelineLibraryCreateInfoKHR": "void", "VkPipelineCreationFeedbackCreateInfo": "void",
    "VkRayTracingPipelineInterfaceCreateInfoKHR": "void",
    "VkResult": "i32", "VkAllocationCallbacks": "void", "VkCopyDescriptorSet": "void",
    "VkCommandBufferInheritanceInfo": "void",
}
decls = []


def resolve(typ):
    """Emit each reachable structure once, after its field dependencies."""
    if typ in names:
        return names[typ]
    node = types[typ]
    category = node.get("category")
    if category == "handle":
        return "u64"
    if category in ("enum", "bitmask", "basetype"):
        return "u32"
    if node.get("alias"):
        return resolve(node.get("alias"))
    assert category in ("struct", "union"), typ
    names[typ] = typ
    fields = []
    for member in node.findall("member"):
        if not is_vulkan(member):
            continue
        name = member.findtext("name")
        if name in ("type", "flags2", "module"):
            name += "Field"
        fields.append(f"    {name}: {field(member)},")
        if name == "sType":
            key = member.get("values")
            decls.append(f"const {key}: u32 = {values[key]}")
    decls.append(f"{category} {typ} {{\n" + "\n".join(fields) + "\n}\n")
    return typ


def field(member):
    decl = (member.text or "") + (member.find("type").tail or "")
    typ = resolve(member.findtext("type"))
    suffix = member.find("name").tail or ""
    if "[" in suffix:
        typ = suffix.strip() + typ
    if "*" in decl:
        typ = ("*const " if "const" in decl else "*") * decl.count("*") + typ
    return typ


def generate(out):
    for extra in ("VkDescriptorSetVariableDescriptorCountLayoutSupport",
                  "VkPhysicalDeviceAccelerationStructurePropertiesKHR", "VkPhysicalDeviceRayTracingPipelinePropertiesKHR",
                  "VkWriteDescriptorSetAccelerationStructureKHR", "VkDescriptorSetLayoutBindingFlagsCreateInfo",
                  "VkDescriptorSetVariableDescriptorCountAllocateInfo", "VkSwapchainPresentFenceInfoKHR",
                  "VkImageFormatProperties", "VkPipelineRenderingCreateInfo",
                  "VkPhysicalDeviceMeshShaderPropertiesEXT", "VkSurfaceCapabilitiesKHR",
                  "VkSurfaceFormatKHR", "VkFormatProperties",
                  "VkPhysicalDeviceDrmPropertiesEXT", "VkPhysicalDeviceRobustness2FeaturesEXT",
                  "VkFormatProperties2", "VkDrmFormatModifierPropertiesListEXT", "VkDrmFormatModifierPropertiesEXT",
                  "VkExternalMemoryImageCreateInfo", "VkImageDrmFormatModifierExplicitCreateInfoEXT",
                  "VkSubresourceLayout", "VkImportMemoryFdInfoKHR",
                  "VkMemoryDedicatedAllocateInfo", "VkMemoryDedicatedRequirements",
                  "VkImagePlaneMemoryRequirementsInfo", "VkBindImagePlaneMemoryInfo",
                  "VkExportFenceCreateInfo", "VkExportSemaphoreCreateInfo", "VkSemaphoreTypeCreateInfo",
                  "VkPhysicalDeviceExternalFenceInfo", "VkExternalFenceProperties",
                  "VkPhysicalDeviceExternalSemaphoreInfo", "VkExternalSemaphoreProperties",
                  "VkPhysicalDeviceImageFormatInfo2", "VkImageFormatProperties2",
                  "VkPhysicalDeviceExternalImageFormatInfo", "VkExternalImageFormatProperties",
                  "VkPhysicalDeviceImageDrmFormatModifierInfoEXT"):
        resolve(extra)
    fields = []
    for name in commands:
        node = procs["vk" + name]
        params = ", ".join(field(p) for p in node.findall("param") if is_vulkan(p))
        ret = resolve(node.findtext("proto/type"))
        sig = f"extern fn({params})" + (f" -> {ret}" if ret != "void" else "")
        fields.append((name, sig))

    header = (out / "gpu.fsc").read_text().split("// std/gpu.fsc")[0]
    with (out / "vk_graphics.fsc").open("w") as f:
        print(header + "// Generated by tests/tools/gen_vk_graphics.py. Vulkan ABI for 64-bit hosts.\n", file=f)
        print("\n".join(decls), file=f)
        print("struct VkGraphicsApi {", file=f)
        for name, sig in fields:
            print(f"    {name}: {sig},", file=f)
        print("}\n\nfn vk_graphics_load(api: *VkGraphicsApi, dev: u64, "
              "gd: extern fn(u64, *const u8) -> *void, dynamic: bool, swap: bool, mesh: bool, indirect: bool, accel: bool, rays: bool) -> bool {", file=f)
        for name, sig in fields:
            print(f'    api.{name} = gd(dev, "vk{name}") as {sig}', file=f)
        for name, _ in fields:
            cond = ""
            if name in optional_commands:
                continue  # optional across API versions or extensions, checked at the call site
            if "AccelerationStructure" in name:
                cond = "accel && "
            elif "RayTracing" in name or name == "CmdTraceRaysKHR":
                cond = "rays && "
            elif name.endswith("KHR"):
                cond = "swap && "
            elif name.endswith("EXT"):
                cond = "mesh && "
            elif name in ("CmdDrawIndirectCount", "CmdDrawIndexedIndirectCount"):
                cond = "indirect && "
            elif name in dynamic_commands:
                cond = "dynamic && "
            print(f"    if {cond}api.{name} as *void == null {{ return false }}", file=f)
        print("    return true\n}", file=f)


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[2] / "std")
