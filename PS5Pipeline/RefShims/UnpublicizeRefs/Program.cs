// Restores exact official Unity visibility flags (protected/internal/private) on BepInEx-publicized
// UnityEngine.Modules reference DLLs using their embedded [BepInEx.AssemblyPublicizer.OriginalAttributes] metadata.
using System.Buffers.Binary;
using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.PortableExecutable;

if (args.Length != 2)
{
    Console.Error.WriteLine("Usage: UnpublicizeRefs <inputDir> <outputDir>");
    return 1;
}

string inputDir = Path.GetFullPath(args[0]);
string outputDir = Path.GetFullPath(args[1]);
Directory.CreateDirectory(outputDir);

int dllCount = 0;
int restoredMembers = 0;

foreach (string srcPath in Directory.GetFiles(inputDir, "*.dll"))
{
    byte[] bytes = File.ReadAllBytes(srcPath);
    using var ms = new MemoryStream(bytes, writable: false);
    using var pe = new PEReader(ms);
    if (!pe.HasMetadata)
    {
        File.WriteAllBytes(Path.Combine(outputDir, Path.GetFileName(srcPath)), bytes);
        continue;
    }

    MetadataReader mr = pe.GetMetadataReader();
    int mdStart = pe.PEHeaders.MetadataStartOffset;

    int typeDefOffset = mdStart + mr.GetTableMetadataOffset(TableIndex.TypeDef);
    int typeDefRowSize = mr.GetTableRowSize(TableIndex.TypeDef);

    int methodDefOffset = mdStart + mr.GetTableMetadataOffset(TableIndex.MethodDef);
    int methodDefRowSize = mr.GetTableRowSize(TableIndex.MethodDef);

    int fieldDefOffset = mdStart + mr.GetTableMetadataOffset(TableIndex.Field);
    int fieldDefRowSize = mr.GetTableRowSize(TableIndex.Field);

    foreach (CustomAttributeHandle caHandle in mr.CustomAttributes)
    {
        CustomAttribute ca = mr.GetCustomAttribute(caHandle);
        if (ca.Constructor.Kind != HandleKind.MethodDefinition)
            continue;
        MethodDefinition ctor = mr.GetMethodDefinition((MethodDefinitionHandle)ca.Constructor);
        TypeDefinition attrType = mr.GetTypeDefinition(ctor.GetDeclaringType());
        if (mr.GetString(attrType.Name) != "OriginalAttributesAttribute")
            continue;

        byte[] blob = mr.GetBlobBytes(ca.Value);
        // CustomAttribute prolog 0x0001 followed by 4-byte int32 enum value
        if (blob.Length < 6 || blob[0] != 1 || blob[1] != 0)
            continue;
        uint origFlags = BinaryPrimitives.ReadUInt32LittleEndian(blob.AsSpan(2, 4));

        EntityHandle parent = ca.Parent;
        int row = MetadataTokens.GetRowNumber(parent);
        if (row <= 0)
            continue;

        if (parent.Kind == HandleKind.MethodDefinition)
        {
            // MethodDef row: RVA (4 bytes), ImplFlags (2 bytes), Flags (2 bytes) -> offset + 6
            // Preserve Virtual/Static/HideBySig/Abstract/NewSlot while restoring MemberAccessMask (0x0007)
            int pos = methodDefOffset + (row - 1) * methodDefRowSize + 6;
            ushort existing = BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(pos, 2));
            ushort updated = (origFlags > 7) ? (ushort)origFlags : (ushort)((existing & ~0x0007) | (origFlags & 0x0007));
            BinaryPrimitives.WriteUInt16LittleEndian(bytes.AsSpan(pos, 2), updated);
            restoredMembers++;
        }
        else if (parent.Kind == HandleKind.FieldDefinition)
        {
            // Field row: Flags (2 bytes) -> offset + 0; preserve Static/InitOnly/Literal while restoring FieldAccessMask (0x0007)
            int pos = fieldDefOffset + (row - 1) * fieldDefRowSize;
            ushort existing = BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(pos, 2));
            ushort updated = (origFlags > 7) ? (ushort)origFlags : (ushort)((existing & ~0x0007) | (origFlags & 0x0007));
            BinaryPrimitives.WriteUInt16LittleEndian(bytes.AsSpan(pos, 2), updated);
            restoredMembers++;
        }
        else if (parent.Kind == HandleKind.TypeDefinition)
        {
            // TypeDef row: Flags (4 bytes) -> offset + 0; preserve Abstract/Sealed/Interface/Layout while restoring VisibilityMask (0x0007)
            int pos = typeDefOffset + (row - 1) * typeDefRowSize;
            uint existing = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(pos, 4));
            uint updated = (origFlags > 7) ? origFlags : ((existing & ~0x0007u) | (origFlags & 0x0007u));
            BinaryPrimitives.WriteUInt32LittleEndian(bytes.AsSpan(pos, 4), updated);
            restoredMembers++;
        }
    }

    File.WriteAllBytes(Path.Combine(outputDir, Path.GetFileName(srcPath)), bytes);
    dllCount++;
}

Console.WriteLine($"Unpublicized {dllCount} DLLs ({restoredMembers} members restored) -> {outputDir}");
return 0;
